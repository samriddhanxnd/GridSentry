"""
Time-aware cascading failure propagation on a NetworkX graph.

Pure: no I/O, no web framework, no clock, no randomness.

Failure model
-------------
A node's incoming edges are split into groups (by `redundancy_group`, else by
`dependency_type`). For each group:

    lost_share = sum(strength of failed providers) / number of providers

The group is lost at the first moment lost_share >= node.failure_threshold.
The node then survives on its backup for that dependency type:

    fails_at = time_lost + backup_duration      (extended by any resupply)

A node with several groups fails at the earliest of them.

With the default threshold of 0.75 and full-strength edges: a single provider
failing loses the group, one of two failing does not (redundancy holds), and
both failing does.
"""
import heapq
from dataclasses import dataclass
from typing import Iterable, Mapping

import networkx as nx

from app.models.schemas import Failure, Resupply, Topology


@dataclass(frozen=True)
class Prediction:
    fails_at: int
    direct: bool
    cause: str | None = None            # provider whose failure tipped the group
    lost_dependency: str | None = None
    lost_at: int | None = None          # when the dependency was lost (backup starts)


def build_graph(topology: Topology) -> nx.DiGraph:
    """Edges point provider -> dependent; parallel dependency types share one nx edge."""
    g = nx.DiGraph()
    for node in sorted(topology.nodes, key=lambda n: n.id):
        if node.id in g:
            raise ValueError(f"Duplicate node id: {node.id}")
        g.add_node(node.id, node=node, groups={})
    seen = set()
    for e in sorted(topology.edges, key=lambda e: (e.destination, e.dependency_type, e.source)):
        for end in (e.source, e.destination):
            if end not in g:
                raise ValueError(f"Dependency {e.source} -> {e.destination} references unknown node {end}")
        group = e.redundancy_group or e.dependency_type
        key = (e.source, e.destination, group)
        if key in seen:
            raise ValueError(f"Duplicate dependency {e.source} -> {e.destination} ({group})")
        seen.add(key)
        g.nodes[e.destination]["groups"].setdefault(group, []).append(e)
        g.add_edge(e.source, e.destination)
    return g


def _deadline(node_id: str, lost_at: int, backup: int, resupplies: Iterable[Resupply]) -> int:
    deadline = lost_at + backup
    for r in sorted(resupplies, key=lambda r: (r.at, r.minutes)):
        # Only counts if it arrives while the node is running on backup.
        if r.node_id == node_id and lost_at <= r.at < deadline:
            deadline = max(deadline, r.at + r.minutes)
    return deadline


def propagate(g: nx.DiGraph, failures: Iterable[Failure],
              resupplies: Iterable[Resupply] = ()) -> dict[str, Prediction]:
    """
    Earliest failure time for every node that will fail if nothing else happens.
    Nodes absent from the result are not predicted to fail.

    Dijkstra-style: nodes are finalised in time order and each is finalised once,
    so cycles terminate and no node is processed twice.
    """
    resupplies = list(resupplies)
    queue: list[tuple[int, int, str, str, str, int]] = []
    for f in failures:
        heapq.heappush(queue, (f.failed_at, 0, f.node_id, "", "", f.failed_at))

    failed: dict[str, Prediction] = {}
    lost: set[tuple[str, str]] = set()
    while queue:
        t, kind, node_id, cause, dep_type, lost_at = heapq.heappop(queue)
        if node_id in failed:
            continue
        failed[node_id] = (Prediction(t, True) if kind == 0
                           else Prediction(t, False, cause, dep_type, lost_at))

        for dep_id in sorted(g.successors(node_id)):
            if dep_id in failed:
                continue
            node = g.nodes[dep_id]["node"]
            for group, edges in g.nodes[dep_id]["groups"].items():
                if (dep_id, group) in lost or not any(e.source == node_id for e in edges):
                    continue
                share = sum(e.strength for e in edges if e.source in failed) / len(edges)
                if share + 1e-9 < node.failure_threshold:
                    continue  # enough redundancy left, for now
                lost.add((dep_id, group))
                kind_of = edges[0].dependency_type
                deadline = _deadline(dep_id, t, node.backup_duration_min.get(kind_of, 0), resupplies)
                heapq.heappush(queue, (deadline, 1, dep_id, node_id, kind_of, t))
    return failed


def cause_chain(result: Mapping[str, Prediction], node_id: str) -> list[str]:
    chain = [node_id]
    while (cause := result[chain[-1]].cause) is not None:
        chain.append(cause)
    return chain[::-1]


def dependency_order(g: nx.DiGraph, node_ids: Iterable[str]) -> list[str]:
    """
    Providers before dependents. Cycles are collapsed into strongly connected
    components first (which makes the graph a DAG); ties break on node id.
    """
    sub = g.subgraph(node_ids)
    dag = nx.condensation(sub)
    key = lambda c: min(dag.nodes[c]["members"])
    return [n for c in nx.lexicographical_topological_sort(dag, key=key)
            for n in sorted(dag.nodes[c]["members"])]
