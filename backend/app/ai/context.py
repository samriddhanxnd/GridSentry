"""Builds the structured JSON given to the model, entirely from engine and dispatcher output."""
import re

from app.engine import dispatch as dp
from app.engine import propagation as pg
from app.models import schemas as s
from app.services.simulation import Conflict, NotFound, SimulationService
from app.services.dispatcher import DispatcherService


def clock(t: int) -> str:
    return f"T+{t // 60:02d}:{t % 60:02d}"


def duration(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} min"
    h, m = divmod(minutes, 60)
    return f"{h} h {m} min" if m else f"{h} h"


class ContextBuilder:
    def __init__(self, sim: SimulationService, dispatcher: DispatcherService):
        self.sim, self.dispatcher = sim, dispatcher
        self.nodes = {n.id: n for n in sim.topology.nodes}
        self.name = {n.id: n.name for n in sim.topology.nodes}

    def _node(self, n: s.NodeState) -> dict:
        out = {"name": self.name[n.node_id], "type": n.type.value, "status": n.status.value,
               "criticality": f"{n.criticality}/10", "risk": f"{n.risk_score}/100 {n.risk_level.value}"}
        if n.status == s.Status.AT_RISK:
            out["predicted_failure"] = clock(n.fails_at)
            out["time_until_failure"] = duration(n.minutes_remaining)
        if n.status == s.Status.FAILED:
            out["failed_at"] = clock(n.fails_at)
        if n.origin == "cascade":
            out["lost_dependency"] = n.lost_dependency
            out["failure_path"] = [self.name[x] for x in n.cause_chain]
            out["backup_duration"] = duration(n.backup_duration_min.get(n.lost_dependency, 0))
        return out

    def _target(self, t: s.RepairTarget) -> dict:
        out = {"priority_rank": t.rank, "repair": t.name, "priority_score": t.priority_score,
               "score_factors": [{"factor": f.label, "points": f.points, "detail": f.detail} for f in t.factors],
               "protects": [{"name": p.name, "outcome": p.outcome, "predicted_failure": clock(p.fails_at)}
                            for p in t.infrastructure_protected]}
        if t.crew:
            out["crew"] = {"name": t.crew.name, "status": t.crew.status, "assigned_by_operator": t.crew.manual,
                           "arrival": clock(t.crew.arrival_at), "completion": clock(t.crew.completion_at),
                           "travel": duration(t.crew.travel_min), "repair_duration": duration(t.crew.repair_min)}
        else:
            out["no_crew_because"] = t.unassigned_reason
        return out

    def simulation(self, at: int, mode: s.ResponseMode) -> dict:
        state = self.sim.state(at, mode)
        view = self.dispatcher.assignments(at, mode)
        return {
            "simulation_time": clock(at),
            "dispatch_mode": "automatic" if mode == "dispatch" else "manual (suggested crews are not yet dispatched)",
            "counts": {"operational": state.metrics.operational, "at_risk": state.metrics.at_risk, "failed": state.metrics.failed},
            "nodes": [self._node(n) for n in state.nodes],
            "incidents": [{"failed_node": self.name[i.failed_node], "severity": i.severity.value,
                           "affected": [a.name for a in i.affected_nodes]} for i in state.incidents],
            "repair_ranking": [self._target(t) for t in view.targets],
            "crews": [{"name": c.name, "specialization": c.specialization, "availability": c.availability} for c in view.crews],
        }

    def incident(self, node_id: str, at: int, mode: s.ResponseMode) -> dict:
        if node_id not in self.nodes:
            raise NotFound(f"Unknown node '{node_id}'")
        state = self.sim.state(at, mode)
        report = next((i for i in state.incidents if i.failed_node == node_id), None)
        if report is None:
            raise Conflict(f"{self.name[node_id]} has no active incident at {clock(at)}")
        by_id = {n.node_id: n for n in state.nodes}
        view = self.dispatcher.assignments(at, mode)
        target = next(t for t in view.targets if t.node_id == node_id)
        affected = [self._node(by_id[a.node_id]) for a in report.affected_nodes if by_id[a.node_id].risk_score > 0]
        return {
            "simulation_time": clock(at),
            "failed_node": {**self._node(by_id[node_id]), "failure_cause": "Failure was triggered in the simulation. No physical cause is modelled."},
            "severity": report.severity.value,
            "affected_infrastructure": affected,
            "repair": self._target(target),
            "other_active_incidents": [self.name[i.failed_node] for i in state.incidents if i.failed_node != node_id],
        }

    def mentioned_nodes(self, text: str) -> list[str]:
        clean = lambda x: " " + " ".join(re.findall(r"[a-z0-9]+", x.lower())) + " "
        q = clean(text)
        hits = []
        for node_id, name in self.name.items():
            aliases = {name, name.replace("Water ", "")} if name.startswith("Water Pump") else {name}
            if any(clean(a) in q for a in aliases):
                hits.append(node_id)
        return sorted(hits)

    def what_if(self, node_id: str, at: int, mode: s.ResponseMode) -> dict:
        """Run the real engine with one hypothetical extra failure. Nothing is saved."""
        with self.sim.lock:
            record = self.sim.repo.load()
        run = dp.build_run(self.sim.graph, self.sim.topology, record, mode)
        active = run.active(at)
        known = [r for r in record.resupplies if r.at <= at]
        now = pg.propagate(self.sim.graph, active, known)
        name = self.name[node_id]
        if node_id in now and now[node_id].fails_at <= at:
            return {"if_this_fails": name, "already_failed": True}
        then = pg.propagate(self.sim.graph, active + [s.Failure(node_id=node_id, failed_at=at)], known)
        changed = sorted((n for n in then if n != node_id and (n not in now or then[n].fails_at < now[n].fails_at)),
                         key=lambda n: (then[n].fails_at, n))
        import networkx as nx
        protected = sorted(self.name[n] for n in nx.descendants(self.sim.graph, node_id) - set(then))
        return {"if_this_fails": name, "at": clock(at), "already_failed": False,
                "would_fail": [{"name": self.name[n], "predicted_failure": clock(then[n].fails_at),
                                "time_until_failure": duration(max(0, then[n].fails_at - at))} for n in changed],
                "downstream_but_not_predicted_to_fail": protected,
                "assumption": "No repairs or backup resupply after this point."}
