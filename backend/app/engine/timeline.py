"""
The whole cascade as an ordered list of moments. Pure; every minute comes from the engine.

The simulation is piecewise: predictions only change when an event happens (a failure, a
repair finishing, an operator restore, a backup resupply). We take one prediction per
stretch between events and read off, for each node, when it loses its supply, when it is
predicted to fail, and when it returns to normal. Crew moments come from the dispatch run.
"""
import networkx as nx

from app.engine import dispatch as dp
from app.engine import propagation as pg
from app.engine import risk as rk
from app.models.schemas import MAX_MIN, ResponseMode, SimulationRecord, TimelineEntry, Topology

# Order of entries that share a minute: causes before consequences.
_RANK = {"failure": 0, "risk": 1, "cascade_failure": 2, "crew_dispatched": 3, "crew_arrived": 4,
         "backup_restored": 5, "repair_complete": 6, "restored": 6, "recovered": 7}


def _clock(t: int) -> str:
    return f"T+{t:02d} min"


def build_timeline(g: nx.DiGraph, topology: Topology, record: SimulationRecord,
                   mode: ResponseMode) -> list[TimelineEntry]:
    names = {n.id: n.name for n in topology.nodes}
    crews = {c.id: c.name for c in topology.crews}
    run = dp.build_run(g, topology, record, mode)
    out: list[TimelineEntry] = []

    def add(t: int, kind: str, node_id: str, text: str, **kw) -> None:
        if 0 <= t <= MAX_MIN:
            out.append(TimelineEntry(t=int(t), kind=kind, node_id=node_id, text=text, **kw))

    # Epochs: the minutes at which the set of facts feeding the prediction changes.
    epochs = sorted({int(x) for i in run.intervals for x in (i.failed_at, i.end) if x != float("inf")}
                    | {r.at for r in record.resupplies})
    epochs = [t for t in epochs if t <= MAX_MIN]
    open_: dict[str, dict] = {}     # node -> {"fails_at", "failed": bool, "direct": bool}
    finished_jobs = {(j.node_id, j.done_at) for j in run.jobs if j.ended == j.done_at}

    for idx, t in enumerate(epochs):
        end = epochs[idx + 1] if idx + 1 < len(epochs) else MAX_MIN + 1
        result = pg.propagate(g, run.active(t), [r for r in record.resupplies if r.at <= t])

        for node_id in sorted(set(open_) - set(result)):   # supply is back: the node returns to normal
            info = open_.pop(node_id)
            if info["direct"]:
                kind, text = (("repair_complete", f"{names[node_id]} repaired and back in service.")
                              if (node_id, t) in finished_jobs
                              else ("restored", f"{names[node_id]} restored by operator."))
                add(t, kind, node_id, text)
            else:
                add(t, "recovered", node_id, f"{names[node_id]} returns to normal.",
                    detail="Its supply has been restored.")

        scores_cache: dict[int, dict[str, int]] = {}
        for node_id, p in sorted(result.items()):
            known = open_.get(node_id)
            if known is None:
                lost = p.lost_at if p.lost_at is not None else t
                if not p.direct and lost >= end:
                    continue   # superseded by the next event before the supply is even lost
                open_[node_id] = {"fails_at": p.fails_at, "failed": False, "direct": p.direct}
                if p.direct:
                    continue   # shown as a failure when it happens
                scores = scores_cache.setdefault(lost, rk.risk_scores(g, result, lost))
                level = rk.level(scores[node_id])
                add(lost, "risk", node_id, f"{names[node_id]} enters {level.value.lower()}-risk status.",
                    detail=(f"Loses {p.lost_dependency}"
                            + (f" when {names[p.cause]} goes down" if p.cause else "")
                            + f"; backup lasts until {_clock(p.fails_at)}."),
                    severity=level, cause_node_id=p.cause, predicted_failure_at=p.fails_at)
            else:
                known["fails_at"] = p.fails_at   # a resupply can move the prediction later

        for node_id, info in sorted(open_.items()):
            if info["failed"] or info["fails_at"] >= end:
                continue
            info["failed"] = True
            p = result[node_id]
            if info["direct"]:
                add(info["fails_at"], "failure", node_id, f"{names[node_id]} fails.", severity=None)
            else:
                add(info["fails_at"], "cascade_failure", node_id, f"{names[node_id]} fails.",
                    detail=f"Lost {p.lost_dependency}" + (f" after {names[p.cause]} went down." if p.cause else "."),
                    cause_node_id=p.cause)

    for r in record.resupplies:
        add(r.at, "backup_restored", r.node_id, f"Backup restored for {names[r.node_id]}.",
            detail=f"Good for {r.minutes} min.")
    for j in run.jobs:
        who = crews[j.crew_id]
        add(j.start, "crew_dispatched", j.node_id, f"{who} dispatched to {names[j.node_id]}.",
            detail=f"Travel {j.travel_min} min, repair {j.repair_min} min." + (" Assigned by operator." if j.manual else ""),
            crew_id=j.crew_id)
        if j.travel_min > 0 and j.arrival_at < j.ended:
            add(j.arrival_at, "crew_arrived", j.node_id, f"{who} arrives at {names[j.node_id]}; repair begins.",
                crew_id=j.crew_id)

    out.sort(key=lambda e: (e.t, _RANK[e.kind], e.node_id, e.crew_id or ""))
    return out
