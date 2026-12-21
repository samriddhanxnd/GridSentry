"""Builds explainable dispatch views and validates operator assignments. Knows nothing about HTTP."""

from app.engine import dispatch as dp
from app.engine import prioritization as pr
from app.models import schemas as s
from app.services.simulation import Conflict, Invalid, NotFound, SimulationService


class DispatcherService:
    def __init__(self, sim: SimulationService):
        self.sim = sim
        self.g, self.topology, self.repo, self.lock = sim.graph, sim.topology, sim.repo, sim.lock
        self.crews = {c.id: c for c in self.topology.crews}

    def assignments(self, at: int, mode: s.ResponseMode) -> s.DispatchResponse:
        with self.lock:
            record = self.repo.load()
        return self._view(record, at, mode)

    def recalculate(self, req: s.RecalculateRequest) -> s.DispatchResponse:
        changes = req.crew_availability or {}
        for crew_id in changes:
            self._crew(crew_id)
        with self.lock:
            record = self.repo.load()
            if req.weights is not None:
                record.weights = req.weights
            for crew_id, available in sorted(changes.items()):
                record.availability = [c for c in record.availability
                                       if not (c.crew_id == crew_id and c.at >= req.at)]
                record.availability.append(s.AvailabilityChange(crew_id=crew_id, available=available, at=req.at))
            if req.weights is not None or changes:
                self.repo.save(record)
        return self._view(record, req.at, req.mode)

    def assign(self, req: s.AssignRequest) -> s.DispatchResponse:
        return self._commit(req, reassign=False)

    def reassign(self, req: s.AssignRequest) -> s.DispatchResponse:
        return self._commit(req, reassign=True)

    # ------------------------------------------------------------ internals

    def _crew(self, crew_id: str) -> s.Crew:
        if crew_id not in self.crews:
            raise NotFound(f"Unknown crew '{crew_id}'")
        return self.crews[crew_id]

    def _commit(self, req: s.AssignRequest, reassign: bool) -> s.DispatchResponse:
        if req.node_id not in self.g:
            raise NotFound(f"Unknown node '{req.node_id}'")
        crew = self._crew(req.crew_id)
        node = self.g.nodes[req.node_id]["node"]
        if pr.repair_minutes(crew, node) is None:
            raise Invalid(f"{crew.name} cannot repair {node.name}: it needs the '{node.repair_skill}' skill")
        with self.lock:
            record = self.repo.load()
            run = dp.build_run(self.g, self.topology, record, req.mode)
            if req.node_id not in {f.node_id for f in run.active(req.at)}:
                raise Conflict(f"{node.name} has no active failure to repair at T={req.at}")
            if crew.id not in {c.id for c in dp.available_crews(self.topology, record, req.at)}:
                raise Conflict(f"{crew.name} is unavailable at T={req.at}")
            current = [j for j in run.jobs if j.active_at(req.at)]
            target_job = next((j for j in current if j.node_id == req.node_id), None)
            crew_job = next((j for j in current if j.crew_id == crew.id), None)
            if target_job and target_job.crew_id == crew.id:
                raise Conflict(f"{crew.name} is already assigned to {node.name}")
            if not reassign:
                if target_job:
                    raise Conflict(f"{node.name} already has {self.crews[target_job.crew_id].name}. Use /api/dispatcher/reassign to replace it")
                if crew_job:
                    other = self.g.nodes[crew_job.node_id]["node"].name
                    raise Conflict(f"{crew.name} is already working on {other}. Use /api/dispatcher/reassign to move it")
            elif not target_job and not crew_job:
                raise Conflict("There is no existing assignment to change. Use /api/dispatcher/assign")
            # Acting earlier on the timeline replaces later decisions about this crew or target.
            record.assignments = [a for a in record.assignments
                                  if a.at < req.at or (a.node_id != req.node_id and a.crew_id != crew.id)]
            record.assignments.append(s.ManualAssignment(node_id=req.node_id, crew_id=crew.id, at=req.at))
            record.scenario_id = None
            self.repo.save(record)
        return self._view(record, req.at, req.mode)

    def _view(self, record: s.SimulationRecord, t: int, mode: s.ResponseMode) -> s.DispatchResponse:
        g = self.g
        name = lambda n: g.nodes[n]["node"].name
        run = dp.build_run(g, self.topology, record, mode)
        active = run.active(t)
        crews = dp.available_crews(self.topology, record, t)
        available_ids = {c.id for c in crews}
        positions = dp.positions_at(g, self.topology, run.jobs, t)
        current = {j.node_id: j for j in run.jobs if j.active_at(t)}
        by_crew = {j.crew_id: j for j in current.values()}
        known = [r for r in record.resupplies if r.at <= t]

        free = [c for c in crews if c.id not in by_crew]
        targets = []
        for rank, scored in enumerate(pr.score_targets(g, active, active, known, crews, positions, record.weights, t), 1):
            node = g.nodes[scored.node_id]["node"]
            job, status = current.get(node.id), None
            if job:
                status = "en_route" if t < job.arrival_at else "repairing"
            else:  # nobody is committed: show who we would send, without double-booking
                job = dp.suggest(g, free, positions, node.id, t)
                if job:
                    status = "suggested"
                    free = [c for c in free if c.id != job.crew_id]
            assigned = None
            if job:
                assigned = s.AssignedCrew(crew_id=job.crew_id, name=self.crews[job.crew_id].name, status=status,
                                          manual=job.manual, travel_min=job.travel_min, repair_min=job.repair_min,
                                          arrival_at=job.arrival_at, completion_at=job.done_at)
            protected = [s.ProtectedNode(
                node_id=n, name=name(n), criticality=g.nodes[n]["node"].criticality, fails_at=when,
                outcome=("unprotected" if job is None else
                         "saved" if when > t and when >= job.done_at else "restored_after_outage"))
                for n, when in scored.protects]
            qualified = any(pr.repair_minutes(c, node) is not None for c in crews)
            reason = None if job else (
                "Every available crew with the right skills is on another job" if qualified
                else f"No available crew has the '{node.repair_skill}' skill")
            top = [f for f in scored.factors if f.points > 0][:3]
            targets.append(s.RepairTarget(
                rank=rank, node_id=node.id, name=node.name, priority_score=scored.score,
                summary=(f"Priority {scored.score:g}/100, driven by " + ", ".join(f"{f.label.lower()} (+{f.points:g})" for f in top)
                         if top else "Priority 0/100 with the current weights"),
                reasons=[f.detail for f in top], factors=scored.factors, crew=assigned, unassigned_reason=reason,
                infrastructure_protected=protected,
                crew_options=[self._option(c, node, t, positions, available_ids, by_crew) for c in self.topology.crews]))

        statuses = []
        for c in self.topology.crews:
            j = by_crew.get(c.id)
            done = [x for x in run.jobs if x.crew_id == c.id and x.ended == x.done_at <= t]
            where = c.location
            if done:
                where = name(max(done, key=lambda x: x.done_at).node_id)
            if j and t >= j.arrival_at:
                where = name(j.node_id)
            statuses.append(s.CrewStatus(
                id=c.id, name=c.name, specialization=c.specialization, skills=sorted(c.repair_capability),
                location=where, repair_capability=c.repair_capability,
                availability="unavailable" if c.id not in available_ids else "assigned" if j else "available",
                current_assignment=j.node_id if j else None,
                estimated_travel_min=max(0, j.arrival_at - t) if j else None,
                estimated_repair_min=j.repair_min if j else None))
        return s.DispatchResponse(at=t, mode=mode, weights=record.weights, revision=record.rev, targets=targets, crews=statuses)

    def _option(self, c: s.Crew, node: s.InfraNode, t: int, positions, available_ids, by_crew) -> s.CrewOption:
        repair = pr.repair_minutes(c, node)
        travel = pr.travel_minutes(c, positions[c.id], node)
        job = by_crew.get(c.id)
        if repair is None:
            eligible, reason = False, f"Lacks the '{node.repair_skill}' skill"
        elif c.id not in available_ids:
            eligible, reason = False, "Unavailable"
        else:
            eligible = True
            mult = c.repair_capability[node.repair_skill]
            reason = "Specialist" if mult == 1 else f"Generalist, repairs take {round((mult - 1) * 100)}% longer"
        return s.CrewOption(crew_id=c.id, name=c.name, eligible=eligible, reason=reason, travel_min=travel,
                            repair_min=repair, completion_at=t + travel + repair if repair else None,
                            current_assignment=job.node_id if job else None)
