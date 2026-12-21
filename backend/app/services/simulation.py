"""Orchestrates storage, engine and response assembly. Knows nothing about HTTP."""
import math
from threading import Lock

import networkx as nx

from app.data.repository import StateRepository, TopologyRepository
from app.engine import dispatch as dp
from app.engine import prioritization as pr
from app.engine import propagation as pg
from app.engine import risk as rk
from app.engine.timeline import build_timeline
from app.models import schemas as s


class NotFound(Exception):
    """Unknown node or scenario."""


class Conflict(Exception):
    """The request is valid but does not fit the simulation's current state."""


class Invalid(Exception):
    """The request can never be valid, e.g. assigning a crew without the required skill."""


class SimulationService:
    def __init__(self, topology_repo: TopologyRepository, state_repo: StateRepository):
        self.topology = topology_repo.load()
        self.graph = pg.build_graph(self.topology)
        self.nodes = sorted(self.topology.nodes, key=lambda n: n.id)
        self.repo = state_repo
        self.lock = Lock()
        self._infrastructure = self._build_infrastructure()

    # ------------------------------------------------------------ queries

    def infrastructure(self) -> s.InfrastructureResponse:
        return self._infrastructure

    def state(self, at: int, mode: s.ResponseMode) -> s.StateResponse:
        with self.lock:
            record = self.repo.load()
        return self._state(record, at, mode)

    def revision(self) -> int:
        with self.lock:
            return self.repo.revision()

    def history(self) -> s.HistoryResponse:
        with self.lock:
            record = self.repo.load()
        entries = self._entries(record)
        return s.HistoryResponse(revision=record.rev, run=record.run, entries=sorted(
            record.archive + entries, key=lambda e: (-e.run, -e.failed_at, e.node_id)))

    def timeline(self, mode: s.ResponseMode) -> s.TimelineResponse:
        with self.lock:
            record = self.repo.load()
        return s.TimelineResponse(mode=mode, revision=record.rev,
                                  entries=build_timeline(self.graph, self.topology, record, mode))

    def forecast(self, mode_step: int = 5) -> s.ForecastResponse:
        with self.lock:
            record = self.repo.load()
        out = {}
        for mode in ("none", "dispatch"):
            run = dp.build_run(self.graph, self.topology, record, mode)
            points = []
            for t in range(0, s.MAX_MIN + 1, mode_step):
                m = self._metrics(self._predict(record, run, t), t)
                points.append(s.ForecastPoint(t=t, failed=m.failed, health_pct=m.health_pct))
            out[mode] = points
        return s.ForecastResponse(**out)

    # ------------------------------------------------------------ commands

    def fail(self, req: s.FailureRequest) -> s.FailureResponse:
        self._require_node(req.node_id)
        with self.lock:
            record = self.repo.load()
            if self._node_state(record, req).status == s.Status.FAILED:
                raise Conflict(f"Node '{req.node_id}' is already failed at T={req.at}")
            kept = []
            for f in record.failures:
                if f.node_id == req.node_id:
                    if f.failed_at >= req.at:
                        continue  # acting earlier on the timeline replaces this node's later history
                    f.restored_at = req.at if f.restored_at is None else min(f.restored_at, req.at)
                kept.append(f)
            record.failures = kept + [s.Failure(node_id=req.node_id, failed_at=req.at)]
            record.scenario_id = None
            self.repo.save(record)
        state = self._state(record, req.at, req.mode)
        incident = next(i for i in state.incidents if i.failed_node == req.node_id)
        return s.FailureResponse(**incident.model_dump(), state=state)

    def restore(self, req: s.RestoreRequest) -> s.RestoreResponse:
        self._require_node(req.node_id)
        with self.lock:
            record = self.repo.load()
            node = self._node_state(record, req)
            if req.backup_minutes is None:
                if not (node.status == s.Status.FAILED and node.origin == "direct"):
                    hint = (f"; restore its root cause '{node.cause_chain[0]}'"
                            if node.origin == "cascade" else "")
                    raise Conflict(f"Node '{req.node_id}' has no direct failure to repair at T={req.at}{hint}")
                for f in record.failures:
                    if f.node_id == req.node_id and f.failed_at <= req.at and (
                            f.restored_at is None or f.restored_at > req.at):
                        f.restored_at = req.at
                action = "node_restored"
            else:
                if not (node.status == s.Status.AT_RISK and node.origin == "cascade"):
                    raise Conflict(f"Node '{req.node_id}' is not running towards a predicted failure at T={req.at}")
                if req.at + req.backup_minutes <= node.fails_at:
                    raise Conflict(f"Node '{req.node_id}' already has backup until T={node.fails_at}")
                record.resupplies.append(s.Resupply(node_id=req.node_id, at=req.at, minutes=req.backup_minutes))
                action = "backup_restored"
            record.scenario_id = None
            self.repo.save(record)
        return s.RestoreResponse(node_id=req.node_id, action=action, state=self._state(record, req.at, req.mode))

    def reset(self, scenario_id: str | None, mode: s.ResponseMode = "none") -> s.StateResponse:
        with self.lock:
            old = self.repo.load()
        # The incident log survives a reset; everything else starts fresh.
        record = s.SimulationRecord(rev=old.rev, run=old.run + 1, archive=(old.archive + [
            e.model_copy(update={"status": "cleared"} if e.status == "active" else {}) for e in self._entries(old)])[-200:])
        if scenario_id is not None:
            scenario = next((x for x in self.topology.scenarios if x.id == scenario_id), None)
            if scenario is None:
                raise NotFound(f"Unknown scenario '{scenario_id}'")
            record.scenario_id = scenario_id
            record.failures = [s.Failure(node_id=r, failed_at=0) for r in scenario.roots]
        with self.lock:
            self.repo.save(record)
        return self._state(record, 0, mode)

    # ------------------------------------------------------------ internals

    def _entries(self, record: s.SimulationRecord) -> list[s.HistoryEntry]:
        names = {n.id: n.name for n in self.nodes}
        out = []
        for f in record.failures:
            state = self._state(record, f.failed_at, "none")
            rep = next((i for i in state.incidents if i.failed_node == f.node_id and i.failed_at == f.failed_at), None)
            if rep is None:  # failed node was already down from an earlier incident at that time
                rep = self._incident(f, {n.node_id: n for n in state.nodes}, names)
            out.append(s.HistoryEntry(
                id=f"run{record.run}:{rep.id}", run=record.run, node_id=f.node_id, name=names[f.node_id],
                failed_at=f.failed_at, resolved_at=f.restored_at,
                status="active" if f.restored_at is None else "restored",
                severity=rep.severity, total_affected=rep.total_affected,
                affected=[names[a.node_id] for a in rep.affected_nodes]))
        return out

    def _require_node(self, node_id: str) -> None:
        if node_id not in self.graph:
            raise NotFound(f"Unknown node '{node_id}'")

    def _node_state(self, record: s.SimulationRecord, req: s.FailureRequest) -> s.NodeState:
        state = self._state(record, req.at, req.mode)
        return next(n for n in state.nodes if n.node_id == req.node_id)

    def _predict(self, record, run: dp.Run, t: int) -> dict[str, pg.Prediction]:
        # Only events that have happened by t are visible to the prediction.
        return pg.propagate(self.graph, run.active(t), [r for r in record.resupplies if r.at <= t])

    def _metrics(self, result: dict[str, pg.Prediction], t: int) -> s.Metrics:
        down = {n for n, p in result.items() if p.fails_at <= t}
        total = sum(n.criticality for n in self.nodes)
        lost = sum(n.criticality for n in self.nodes if n.id in down)
        return s.Metrics(
            operational=len(self.nodes) - len(result), at_risk=len(result) - len(down), failed=len(down),
            population_at_failed_nodes=sum(n.population_served for n in self.nodes if n.id in down),
            health_pct=math.floor(1000 * (1 - lost / total) + 0.5) / 10 if total else 100.0)

    def _state(self, record: s.SimulationRecord, t: int, mode: s.ResponseMode) -> s.StateResponse:
        run = dp.build_run(self.graph, self.topology, record, mode)
        result = self._predict(record, run, t)
        scores = rk.risk_scores(self.graph, result, t)
        nodes = [self._describe(n, result, scores, run, t) for n in self.nodes]
        by_id = {n.node_id: n for n in nodes}
        names = {n.id: n.name for n in self.nodes}

        alerts = [s.Alert(
            node_id=n.node_id,
            severity="critical" if n.status == s.Status.FAILED else "warning",
            message=(f"{names[n.node_id]} is offline" if n.status == s.Status.FAILED else
                     f"{names[n.node_id]} predicted to fail in {n.minutes_remaining} min (loss of {n.lost_dependency})"))
            for n in sorted((x for x in nodes if x.status != s.Status.OPERATIONAL),
                            key=lambda x: (x.fails_at, x.node_id))]

        incidents = [self._incident(f, by_id, names) for f in
                     sorted(run.active(t), key=lambda f: (f.failed_at, f.node_id))]

        events = [s.Event(t=f.failed_at, node_id=f.node_id, event="Failure simulated") for f in record.failures]
        events += [s.Event(t=f.restored_at, node_id=f.node_id, event="Restored by operator")
                   for f in record.failures if f.restored_at is not None]
        events += [s.Event(t=r.at, node_id=r.node_id, event=f"Backup restored for {r.minutes} min")
                   for r in record.resupplies]
        crew_names = {c.id: c.name for c in self.topology.crews}
        events += [s.Event(t=a.at, node_id=a.node_id, event=f"{crew_names[a.crew_id]} assigned by operator")
                   for a in record.assignments]
        events.sort(key=lambda e: (e.t, e.node_id, e.event))

        return s.StateResponse(at=t, mode=mode, scenario_id=record.scenario_id, nodes=nodes,
                               metrics=self._metrics(result, t), alerts=alerts, incidents=incidents,
                               events=events, revision=record.rev)

    def _describe(self, node: s.InfraNode, result, scores, run: dp.Run, t: int) -> s.NodeState:
        common = dict(node_id=node.id, type=node.type, criticality=node.criticality,
                      backup_duration_min=node.backup_duration_min, failure_threshold=node.failure_threshold,
                      risk_score=scores[node.id], risk_level=rk.level(scores[node.id]))
        p = result.get(node.id)
        if p is None:
            return s.NodeState(**common, status=s.Status.OPERATIONAL, recovery_status=s.RecoveryStatus.NOT_REQUIRED,
                               origin=None, fails_at=None, minutes_remaining=None, lost_dependency=None,
                               cause_chain=[], health=100)
        down = p.fails_at <= t
        remaining = max(0, p.fails_at - t)
        if p.direct:
            job = next((j for j in run.jobs if j.node_id == node.id and j.active_at(t)), None)
            if job is None:
                recovery = s.RecoveryStatus.AWAITING_CREW
            elif t < job.arrival_at:
                recovery = s.RecoveryStatus.CREW_EN_ROUTE
            else:
                recovery = s.RecoveryStatus.UNDER_REPAIR
        else:
            recovery = s.RecoveryStatus.WAITING_ON_UPSTREAM
        health = 0 if down else min(99, max(1, round(100 * remaining / max(1, p.fails_at - p.lost_at))))
        return s.NodeState(**common, status=s.Status.FAILED if down else s.Status.AT_RISK,
                           recovery_status=recovery, origin="direct" if p.direct else "cascade",
                           fails_at=p.fails_at, minutes_remaining=remaining, lost_dependency=p.lost_dependency,
                           cause_chain=pg.cause_chain(result, node.id), health=health)

    def _incident(self, f: s.Failure, by_id: dict[str, s.NodeState], names: dict[str, str]) -> s.IncidentReport:
        root = f.node_id
        downstream = nx.descendants(self.graph, root) - {root}
        direct = set(self.graph.successors(root)) - {root}
        order = pg.dependency_order(self.graph, downstream)
        affected = [s.AffectedNode(node_id=n, name=names[n], status=by_id[n].status, risk_score=by_id[n].risk_score,
                                   risk_level=by_id[n].risk_level, estimated_failure_at=by_id[n].fails_at)
                    for n in order]
        if affected:
            severity = rk.level(max(a.risk_score for a in affected))
        else:
            c = by_id[root].criticality
            severity = (s.RiskLevel.HIGH if c >= 8 else s.RiskLevel.MODERATE if c >= 5 else s.RiskLevel.LOW)
        return s.IncidentReport(
            id=f"{root}@{f.failed_at}", failed_node=root, failed_at=f.failed_at,
            directly_affected=[n for n in order if n in direct],
            indirectly_affected=[n for n in order if n not in direct],
            affected_nodes=affected,
            risk_scores={n: by_id[n].risk_score for n in order},
            estimated_failure_times={n: by_id[n].fails_at for n in order},
            total_affected=len(order),
            critical_infrastructure_at_risk=[a.node_id for a in affected
                                             if by_id[a.node_id].criticality >= 8 and a.status != s.Status.OPERATIONAL],
            severity=severity)

    def _build_infrastructure(self) -> s.InfrastructureResponse:
        raw = {n.id: pr.weighted_outage(self.graph, pg.propagate(self.graph, [s.Failure(node_id=n.id, failed_at=0)]), 0)
               for n in self.nodes}
        top = max(raw.values(), default=0) or 1
        return s.InfrastructureResponse(
            city=self.topology.city, edges=self.topology.edges, crews=self.topology.crews,
            scenarios=self.topology.scenarios,
            nodes=[s.InfrastructureNode(**n.model_dump(), impact_score=round(100 * raw[n.id] / top, 1),
                                        downstream_count=len(nx.descendants(self.graph, n.id) - {n.id}))
                   for n in self.topology.nodes])
