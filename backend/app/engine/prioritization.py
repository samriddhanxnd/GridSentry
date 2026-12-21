"""
Explainable repair prioritization. Pure: no I/O, no web framework.

    priority = 100 * sum(weight_i * factor_i) / sum(weight_i)

Every factor is between 0 and 1. Default weights (see schemas.Weights):

    criticality     0.30  most important node at stake: criticality/10 x type importance
    urgency         0.20  1 - (minutes to next predicted failure / 240); 1 if one has already happened
    downstream      0.15  downstream nodes this repair protects / 5, capped at 1
    no_alternative  0.15  share of direct dependents with no working alternative provider
    repair_duration 0.10  1 - (repair minutes / 240); quick wins score higher
    crew_fit        0.10  best available qualified crew: 60% short travel, 40% specialization

"Type importance" is what makes a hospital outrank an ordinary facility of similar
criticality. The score measures how much a repair matters; which crew does it is
decided separately in dispatch.py.
"""
from dataclasses import dataclass
from math import ceil, hypot
from typing import Iterable, Mapping

import networkx as nx

from app.engine.propagation import Prediction, propagate
from app.models.schemas import Crew, Failure, NodeType as T, Resupply, ScoreFactor, Weights

TYPE_IMPORTANCE = {
    T.HOSPITAL: 1.00, T.EMERGENCY_SERVICE: 1.00, T.TREATMENT_PLANT: 0.85, T.SUBSTATION: 0.80,
    T.WATER_PUMP: 0.75, T.DATA_CENTER: 0.70, T.MOBILE_TOWER: 0.65, T.TRAFFIC_CONTROL: 0.55,
}
URGENCY_WINDOW_MIN = 240
DURATION_CAP_MIN = 240
DOWNSTREAM_CAP = 5
TRAVEL_CAP_MIN = 60
HORIZON_MIN = 720

Position = tuple[float, float]


def weighted_outage(g: nx.DiGraph, result: Mapping[str, Prediction], now: int) -> float:
    """Criticality-weighted outage minutes over the horizon. Used for static impact scores."""
    end = now + HORIZON_MIN
    return sum(g.nodes[n]["node"].criticality * max(0, end - max(p.fails_at, now))
               for n, p in result.items())


def travel_minutes(crew: Crew, position: Position, node) -> int:
    return ceil(hypot(position[0] - node.x, position[1] - node.y) / crew.speed_kmh * 60)


def repair_minutes(crew: Crew, node) -> int | None:
    multiplier = crew.repair_capability.get(node.repair_skill)
    return None if multiplier is None else ceil(node.repair_min * multiplier)


@dataclass(frozen=True)
class Scored:
    node_id: str
    score: float
    factors: list[ScoreFactor]
    protects: list[tuple[str, int]]  # (node id, predicted failure time), soonest first


def score_targets(g: nx.DiGraph, failures: list[Failure], targets: Iterable[Failure],
                  resupplies: Iterable[Resupply], crews: Iterable[Crew],
                  positions: Mapping[str, Position], weights: Weights, now: int) -> list[Scored]:
    """Score `targets` in the context of all active `failures`. Highest priority first."""
    resupplies, crews = list(resupplies), list(crews)
    baseline = propagate(g, failures, resupplies)
    raw_weights = weights.model_dump()
    total_weight = sum(raw_weights.values())
    out = []
    for f in targets:
        node = g.nodes[f.node_id]["node"]
        without = propagate(g, [o for o in failures if o.node_id != f.node_id], resupplies)
        protects = sorted(
            ((n, p.fails_at) for n, p in baseline.items()
             if n != f.node_id and (n not in without or without[n].fails_at > p.fails_at)),
            key=lambda x: (x[1], x[0]))
        name = lambda n: g.nodes[n]["node"].name
        factors: dict[str, tuple[str, float, str]] = {}

        count = len(protects)
        factors["downstream"] = ("Downstream nodes protected", min(1, count / DOWNSTREAM_CAP),
            f"Protects {count} downstream node{'s' if count != 1 else ''}" if count
            else "No downstream node is currently predicted to fail because of this")

        def importance(n: str) -> float:
            x = g.nodes[n]["node"]
            return x.criticality / 10 * TYPE_IMPORTANCE[x.type]
        top = max([f.node_id] + [n for n, _ in protects], key=lambda n: (importance(n), n == f.node_id, n))
        top_node = g.nodes[top]["node"]
        factors["criticality"] = ("Criticality of infrastructure", importance(top),
            f"{'Is itself' if top == f.node_id else 'Protects'} {top_node.name} (criticality {top_node.criticality}/10)")

        if not protects:
            urgency, detail = 0.0, "No downstream failure is pending"
        elif protects[0][1] <= now:
            urgency, detail = 1.0, f"{name(protects[0][0])} has already gone offline"
        else:
            left = protects[0][1] - now
            urgency = max(0.0, 1 - left / URGENCY_WINDOW_MIN)
            detail = f"Next predicted failure is {name(protects[0][0])} in {left} min"
        factors["urgency"] = ("Time before next failure", urgency, detail)

        factors["repair_duration"] = ("Repair duration",
            1 - min(node.repair_min, DURATION_CAP_MIN) / DURATION_CAP_MIN,
            f"Standard repair takes {node.repair_min} min")

        dependents = sorted(set(g.successors(f.node_id)) - {f.node_id})
        stranded = []
        for d in dependents:
            for edges in g.nodes[d]["groups"].values():
                sources = {e.source for e in edges}
                if f.node_id in sources and not any(s not in baseline for s in sources):
                    stranded.append(d)
                    break
        if not dependents:
            alt, detail = 1.0, "Nothing else can provide this facility's own service"
        else:
            alt = len(stranded) / len(dependents)
            detail = (f"{len(stranded)} of {len(dependents)} direct dependents have no working alternative"
                      if stranded else "All direct dependents still have a working alternative")
        factors["no_alternative"] = ("Lack of alternative infrastructure", alt, detail)

        fits = []
        for c in crews:
            repair = repair_minutes(c, node)
            if repair is not None:
                travel = travel_minutes(c, positions[c.id], node)
                fit = 0.6 * (1 - min(travel, TRAVEL_CAP_MIN) / TRAVEL_CAP_MIN) + 0.4 / c.repair_capability[node.repair_skill]
                fits.append((-fit, c.id, c, travel))
        if fits:
            neg, _, c, travel = min(fits, key=lambda x: x[:2])
            kind = "specialist" if c.repair_capability[node.repair_skill] == 1 else "generalist"
            factors["crew_fit"] = ("Crew travel and specialization", -neg, f"Best fit is {c.name}, a {kind} {travel} min away")
        else:
            factors["crew_fit"] = ("Crew travel and specialization", 0.0, f"No available crew can do {node.repair_skill} repairs")

        items = [s for s in (ScoreFactor(
            key=k, label=label, value=round(v, 3), weight=round(raw_weights[k] / total_weight, 3),
            points=round(100 * raw_weights[k] * v / total_weight, 1), detail=d)
            for k, (label, v, d) in factors.items())]
        score = round(100 * sum(raw_weights[k] * v for k, (_, v, _) in factors.items()) / total_weight, 1)
        items.sort(key=lambda x: (-x.points, x.key))
        out.append(Scored(f.node_id, score, items, protects))
    return sorted(out, key=lambda x: (-x.score, x.node_id))
