"""
Replays the event timeline and decides who is repairing what, when. Pure.

At every event time, in order:
  1. jobs that are due finish, and close their failure
  2. jobs whose failure was restored by an operator are released
  3. jobs whose crew became unavailable are cancelled
  4. manual assignments made at this time are applied (they pre-empt existing jobs)
  5. in "dispatch" mode, open failures are ranked and each takes the free qualified
     crew that can finish it soonest

Rankings are therefore recalculated after every failure, restoration and crew change.
Automatic dispatch never pulls a crew off a job; only an operator can.
"""
from dataclasses import dataclass
from math import inf

import networkx as nx

from app.engine import prioritization as pr
from app.models.schemas import MAX_MIN, Crew, Failure, ResponseMode, SimulationRecord, Topology


@dataclass
class Interval:
    node_id: str
    failed_at: int
    end: float


@dataclass
class Job:
    node_id: str
    crew_id: str
    start: int
    travel_min: int
    repair_min: int
    manual: bool
    ended: float = inf

    @property
    def arrival_at(self) -> int:
        return self.start + self.travel_min

    @property
    def done_at(self) -> int:
        return self.arrival_at + self.repair_min

    def active_at(self, t: int) -> bool:
        return self.start <= t < self.ended


@dataclass
class Run:
    intervals: list[Interval]
    jobs: list[Job]

    def active(self, t: int) -> list[Failure]:
        return [Failure(node_id=i.node_id, failed_at=i.failed_at)
                for i in self.intervals if i.failed_at <= t < i.end]


def available_crews(topology: Topology, record: SimulationRecord, t: int) -> list[Crew]:
    status = {c.id: c.available for c in topology.crews}
    for change in sorted(record.availability, key=lambda c: c.at):  # stable: later entries win ties
        if change.at <= t:
            status[change.crew_id] = change.available
    return sorted((c for c in topology.crews if status[c.id]), key=lambda c: c.id)


def positions_at(g: nx.DiGraph, topology: Topology, jobs: list[Job], t: int) -> dict[str, pr.Position]:
    """A crew starts from the site of the last job it completed, else from its base."""
    pos = {c.id: (c.x, c.y) for c in topology.crews}
    for j in sorted(jobs, key=lambda j: j.done_at):
        if j.ended == j.done_at <= t:
            node = g.nodes[j.node_id]["node"]
            pos[j.crew_id] = (node.x, node.y)
    return pos


def make_job(g, crew: Crew, position: pr.Position, node_id: str, t: int, manual: bool) -> Job:
    node = g.nodes[node_id]["node"]
    return Job(node_id, crew.id, t, pr.travel_minutes(crew, position, node), pr.repair_minutes(crew, node), manual)


def suggest(g, free: list[Crew], positions, node_id: str, t: int) -> Job | None:
    node = g.nodes[node_id]["node"]
    options = [make_job(g, c, positions[c.id], node_id, t, manual=False)
               for c in free if pr.repair_minutes(c, node) is not None]
    return min(options, key=lambda j: (j.done_at, j.crew_id), default=None)


def build_run(g: nx.DiGraph, topology: Topology, record: SimulationRecord, mode: ResponseMode) -> Run:
    run = Run([Interval(f.node_id, f.failed_at, inf if f.restored_at is None else f.restored_at)
               for f in record.failures], [])
    times = {int(x) for i in run.intervals for x in (i.failed_at, i.end) if x != inf}
    for events in (record.resupplies, record.assignments, record.availability):
        times |= {e.at for e in events}
    crews_by_id = {c.id: c for c in topology.crews}

    t = -1
    while later := [x for x in times if t < x <= MAX_MIN]:
        t = min(later)
        open_jobs = lambda: [j for j in run.jobs if j.ended == inf]

        for j in open_jobs():  # 1. completions
            if j.done_at == t:
                j.ended = t
                for i in run.intervals:
                    if i.node_id == j.node_id and i.failed_at <= t < i.end:
                        i.end = t

        active = run.active(t)
        active_ids = {f.node_id for f in active}
        crews = available_crews(topology, record, t)
        available_ids = {c.id for c in crews}
        for j in open_jobs():  # 2 and 3. releases
            if j.node_id not in active_ids or j.crew_id not in available_ids:
                j.ended = t

        positions = positions_at(g, topology, run.jobs, t)
        for a in record.assignments:  # 4. operator decisions
            if a.at != t or a.node_id not in active_ids or a.crew_id not in available_ids:
                continue
            for j in open_jobs():
                if j.node_id == a.node_id or j.crew_id == a.crew_id:
                    j.ended = t
            job = make_job(g, crews_by_id[a.crew_id], positions[a.crew_id], a.node_id, t, manual=True)
            run.jobs.append(job)
            times.add(job.done_at)

        if mode == "dispatch":  # 5. automatic assignment
            covered = {j.node_id for j in open_jobs()}
            targets = [f for f in active if f.node_id not in covered]
            known = [r for r in record.resupplies if r.at <= t]
            for target in pr.score_targets(g, active, targets, known, crews, positions, record.weights, t):
                busy = {j.crew_id for j in open_jobs()}
                job = suggest(g, [c for c in crews if c.id not in busy], positions, target.node_id, t)
                if job:
                    run.jobs.append(job)
                    times.add(job.done_at)
    return run
