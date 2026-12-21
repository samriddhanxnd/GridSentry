"""
Deterministic, rule-based risk scoring (0-100).

    raw = 100 * ( 0.35 * exposure      dependency strength that is, or will be, lost
                + 0.25 * criticality   node criticality / 10
                + 0.25 * urgency       1 - minutes_remaining / 240, floored at 0
                + 0.15 * upstream )    failed or failing direct providers / 3, capped at 1

exposure
    For each dependency group:  sum(strength_i * p_i) / number of providers,
    taking the worst group. p_i = 1 if provider i is failed or predicted to fail,
    otherwise half of that provider's own risk (risk / 200), which is how risk
    keeps flowing downstream with decay.

urgency
    0 if the node is not predicted to fail. 1 when no backup time is left.

Final score
    - node already FAILED:           100
    - node predicted to fail:        round(raw)
    - node protected by redundancy:  round(0.6 * raw)   (mitigation factor)
    - node with no upstream trouble: 0

Levels: 0-24 Low, 25-49 Moderate, 50-74 High, 75-100 Critical.
"""
import math
from typing import Mapping

import networkx as nx

from app.engine.propagation import Prediction, dependency_order
from app.models.schemas import RiskLevel

W_EXPOSURE, W_CRITICALITY, W_URGENCY, W_UPSTREAM = 0.35, 0.25, 0.25, 0.15
URGENCY_WINDOW_MIN = 240
UPSTREAM_SATURATION = 3
REDUNDANCY_MITIGATION = 0.6


def level(score: int) -> RiskLevel:
    if score >= 75:
        return RiskLevel.CRITICAL
    if score >= 50:
        return RiskLevel.HIGH
    if score >= 25:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def risk_scores(g: nx.DiGraph, predictions: Mapping[str, Prediction], now: int) -> dict[str, int]:
    roots = [n for n, p in predictions.items() if p.direct]
    affected = set(roots)
    for root in roots:
        affected |= nx.descendants(g, root)

    scores = {n: 0 for n in g}
    # Predicted failures first (their score needs no upstream scores), then the
    # protected nodes in dependency order so providers are scored before dependents.
    order = dependency_order(g, affected)
    for protected_pass in (False, True):
        for n in order:
            p = predictions.get(n)
            if (p is None) != protected_pass:
                continue
            if p is not None and p.fails_at <= now:
                scores[n] = 100
                continue
            node = g.nodes[n]["node"]
            exposure = 0.0
            for edges in g.nodes[n]["groups"].values():
                total = sum(e.strength * (1.0 if e.source in predictions else scores[e.source] / 200)
                            for e in edges)
                exposure = max(exposure, total / len(edges))
            if p is None and exposure == 0:
                continue
            urgency = 0.0 if p is None else max(0.0, 1 - (p.fails_at - now) / URGENCY_WINDOW_MIN)
            failing = sum(1 for s in g.predecessors(n) if s in predictions)
            raw = 100 * (W_EXPOSURE * exposure
                         + W_CRITICALITY * node.criticality / 10
                         + W_URGENCY * urgency
                         + W_UPSTREAM * min(1.0, failing / UPSTREAM_SATURATION))
            if p is None:
                raw *= REDUNDANCY_MITIGATION
            scores[n] = min(100, math.floor(raw + 0.5))
    return scores
