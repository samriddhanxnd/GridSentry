"""Unit tests for the prediction engine. No HTTP, no files (except the seed city)."""
import random

import pytest

from app.data.repository import JsonTopologyRepository
from app.engine.propagation import build_graph, cause_chain, dependency_order, propagate
from app.engine.risk import level, risk_scores
from app.models.schemas import Dependency, Failure, InfraNode, Resupply, Topology


def node(id, backup=None, threshold=0.75, criticality=5):
    return InfraNode(id=id, name=id, type="substation", criticality=criticality,
                     backup_duration_min=backup or {}, failure_threshold=threshold, repair_skill="x")


def dep(src, dst, kind="power", strength=1.0, group=None):
    return Dependency(source=src, destination=dst, dependency_type=kind, strength=strength, redundancy_group=group)


def graph(nodes, edges):
    return build_graph(Topology(city="test", nodes=nodes, edges=edges))


def fail(*ids, at=0):
    return [Failure(node_id=i, failed_at=at) for i in ids]


def times(result):
    return {k: v.fails_at for k, v in result.items()}


# ---------------------------------------------------------------- direct dependencies

class TestDirectDependencies:
    def test_dependent_fails_when_its_backup_runs_out(self):
        g = graph([node("sub"), node("pump", {"power": 90})], [dep("sub", "pump")])
        assert times(propagate(g, fail("sub"))) == {"sub": 0, "pump": 90}

    def test_no_backup_means_immediate_failure(self):
        g = graph([node("sub"), node("pump")], [dep("sub", "pump")])
        assert times(propagate(g, fail("sub")))["pump"] == 0

    def test_backup_starts_at_the_time_of_failure(self):
        g = graph([node("sub"), node("pump", {"power": 90})], [dep("sub", "pump")])
        assert times(propagate(g, fail("sub", at=30)))["pump"] == 120

    def test_earliest_lost_dependency_wins(self):
        g = graph([node("p"), node("w"), node("h", {"power": 240, "water": 60})],
                  [dep("p", "h"), dep("w", "h", "water")])
        result = propagate(g, fail("p", "w"))
        assert (result["h"].fails_at, result["h"].lost_dependency) == (60, "water")

    def test_failure_does_not_travel_upstream(self):
        g = graph([node("sub"), node("pump", {"power": 90})], [dep("sub", "pump")])
        assert times(propagate(g, fail("pump"))) == {"pump": 0}

    def test_spec_example_substation_a_and_water_pump_4(self):
        g = build_graph(JsonTopologyRepository().load())
        assert propagate(g, fail("sub_a"))["pump_4"].fails_at == 90


# ---------------------------------------------------------------- multiple cascading failures

class TestCascades:
    chain = ([node("a"), node("b", {"power": 30}), node("c", {"power": 45}), node("d", {"power": 10})],
             [dep("a", "b"), dep("b", "c"), dep("c", "d")])

    def test_backup_times_accumulate_down_a_chain(self):
        assert times(propagate(graph(*self.chain), fail("a"))) == {"a": 0, "b": 30, "c": 75, "d": 85}

    def test_cause_chain_traces_back_to_the_root(self):
        assert cause_chain(propagate(graph(*self.chain), fail("a")), "d") == ["a", "b", "c", "d"]

    def test_diamond_processes_the_shared_node_once_at_the_right_time(self):
        g = graph([node("a"), node("b", {"power": 10}), node("c", {"power": 50}), node("d", {"x": 5, "y": 5})],
                  [dep("a", "b"), dep("a", "c"), dep("b", "d", "x"), dep("c", "d", "y")])
        assert times(propagate(g, fail("a")))["d"] == 15

    def test_results_come_back_in_dependency_order(self):
        g = graph(*self.chain)
        assert dependency_order(g, ["d", "b", "c"]) == ["b", "c", "d"]

    @pytest.mark.parametrize("seed", range(300))
    def test_matches_brute_force_on_random_cyclic_graphs(self, seed):
        rng = random.Random(seed)
        ids = [f"n{i}" for i in range(12)]
        nodes = [node(i, {f"t{k}": rng.randint(0, 100) for k in range(3)}, threshold=rng.choice([.3, .5, .75, 1]))
                 for i in ids]
        edges = [dep(s, d, f"t{k}", strength=rng.choice([.4, .8, 1]))
                 for d in ids for k in range(rng.randint(0, 3)) for s in rng.sample(ids, rng.randint(1, 3))]
        g = graph(nodes, edges)
        failures = [Failure(node_id=i, failed_at=rng.randint(0, 80)) for i in rng.sample(ids, 3)]
        best = {f.node_id: f.failed_at for f in failures}
        changed = True
        while changed:  # naive fixed-point iteration as the oracle
            changed = False
            for n in nodes:
                for es in g.nodes[n.id]["groups"].values():
                    share = 0.0
                    for t, strength in sorted((best[e.source], e.strength) for e in es if e.source in best):
                        share += strength / len(es)
                        if share + 1e-9 >= n.failure_threshold:
                            when = t + n.backup_duration_min[es[0].dependency_type]
                            if when < best.get(n.id, float("inf")):
                                best[n.id], changed = when, True
                            break
        assert times(propagate(g, failures)) == best


# ---------------------------------------------------------------- redundant dependencies

class TestRedundancy:
    def two_pumps(self, **kw):
        return graph([node("p4"), node("p5"), node("wtp", {"water": 90}, criticality=9, **kw)],
                     [dep("p4", "wtp", "water"), dep("p5", "wtp", "water")])

    def test_one_of_two_providers_failing_does_not_fail_the_node(self):
        assert "wtp" not in propagate(self.two_pumps(), fail("p4"))

    def test_both_providers_failing_does(self):
        assert times(propagate(self.two_pumps(), fail("p4", "p5")))["wtp"] == 90

    def test_backup_starts_when_the_last_provider_fails(self):
        f = [Failure(node_id="p4", failed_at=0), Failure(node_id="p5", failed_at=100)]
        assert times(propagate(self.two_pumps(), f))["wtp"] == 190

    def test_redundancy_reduces_risk_without_removing_it(self):
        g = self.two_pumps()
        one = risk_scores(g, propagate(g, fail("p4")), 0)["wtp"]
        both = risk_scores(g, propagate(g, fail("p4", "p5")), 0)["wtp"]
        assert 0 < one < both

    def test_failure_threshold_is_respected(self):
        assert "wtp" in propagate(self.two_pumps(threshold=0.5), fail("p4"))

    def test_weak_dependency_alone_cannot_fail_a_node(self):
        g = graph([node("tower"), node("traffic")], [dep("tower", "traffic", "comms", strength=0.4)])
        result = propagate(g, fail("tower"))
        assert "traffic" not in result
        assert risk_scores(g, result, 0)["traffic"] > 0

    def test_separate_redundancy_groups_do_not_cover_for_each_other(self):
        g = graph([node("a"), node("b"), node("n")], [dep("a", "n", group="main"), dep("b", "n", group="control")])
        assert "n" in propagate(g, fail("a"))


# ---------------------------------------------------------------- cyclic graphs

class TestCycles:
    def ring(self):
        return graph([node("a", {"power": 5}), node("b", {"power": 7}), node("c", {"power": 11})],
                     [dep("a", "b"), dep("b", "c"), dep("c", "a")])

    def test_propagation_terminates_and_visits_each_node_once(self):
        assert times(propagate(self.ring(), fail("a"))) == {"a": 0, "b": 7, "c": 18}

    def test_a_cycle_with_no_failures_is_stable(self):
        assert propagate(self.ring(), []) == {}

    def test_self_dependency(self):
        g = graph([node("a", {"power": 5})], [dep("a", "a")])
        assert times(propagate(g, fail("a"))) == {"a": 0}

    def test_dependency_order_is_defined_for_cycles(self):
        assert dependency_order(self.ring(), ["c", "a", "b"]) == ["a", "b", "c"]

    def test_risk_scoring_terminates_on_a_protected_cycle(self):
        g = graph([node("root"), node("spare"), node("x"), node("y")],
                  [dep("root", "x"), dep("spare", "x"), dep("x", "y"), dep("y", "x", "control", strength=.3)])
        scores = risk_scores(g, propagate(g, fail("root")), 0)
        assert scores["x"] > 0 and scores["y"] > 0


# ---------------------------------------------------------------- restoration before predicted failure

class TestRestoration:
    def g(self):
        return graph([node("sub"), node("pump", {"power": 90}), node("plant", {"water": 30})],
                     [dep("sub", "pump"), dep("pump", "plant", "water")])

    def test_repairing_the_root_cancels_the_prediction(self):
        assert propagate(self.g(), []) == {}

    def test_restoring_backup_before_the_deadline_moves_it(self):
        r = propagate(self.g(), fail("sub"), [Resupply(node_id="pump", at=60, minutes=120)])
        assert times(r) == {"sub": 0, "pump": 180, "plant": 210}

    def test_restoring_backup_after_the_deadline_changes_nothing(self):
        r = propagate(self.g(), fail("sub"), [Resupply(node_id="pump", at=95, minutes=120)])
        assert times(r)["pump"] == 90

    def test_a_short_resupply_never_brings_the_failure_forward(self):
        r = propagate(self.g(), fail("sub"), [Resupply(node_id="pump", at=10, minutes=5)])
        assert times(r)["pump"] == 90

    def test_resupplies_chain(self):
        r = propagate(self.g(), fail("sub"),
                      [Resupply(node_id="pump", at=150, minutes=100), Resupply(node_id="pump", at=60, minutes=120)])
        assert times(r)["pump"] == 250


# ---------------------------------------------------------------- multiple simultaneous incidents

class TestSimultaneousIncidents:
    def city(self):
        return build_graph(JsonTopologyRepository().load())

    def test_either_pump_alone_is_survivable(self):
        for pump in ("pump_4", "pump_5"):
            assert "wtp" not in propagate(self.city(), fail(pump))

    def test_both_pumps_together_cascade_to_both_hospitals(self):
        r = times(propagate(self.city(), fail("pump_4", "pump_5")))
        assert (r["wtp"], r["hosp_a"], r["hosp_b"]) == (90, 210, 210)

    def test_input_order_does_not_matter(self):
        assert propagate(self.city(), fail("sub_a", "sub_b")) == propagate(self.city(), fail("sub_b", "sub_a"))


# ---------------------------------------------------------------- risk model

@pytest.mark.parametrize("score,expected", [
    (0, "Low"), (24, "Low"), (25, "Moderate"), (49, "Moderate"),
    (50, "High"), (74, "High"), (75, "Critical"), (100, "Critical")])
def test_risk_level_boundaries(score, expected):
    assert level(score).value == expected


def test_risk_rises_as_backup_runs_down():
    g = build_graph(JsonTopologyRepository().load())
    p = propagate(g, fail("sub_a"))
    series = [risk_scores(g, p, t)["pump_4"] for t in (0, 30, 60, 89, 90)]
    assert series == sorted(series) and series[0] < series[-1] == 100


def test_unaffected_nodes_score_zero():
    g = build_graph(JsonTopologyRepository().load())
    assert risk_scores(g, propagate(g, fail("data_center")), 0)["pump_4"] == 0


def test_unknown_node_in_an_edge_is_rejected():
    with pytest.raises(ValueError, match="unknown node"):
        graph([node("a")], [dep("ghost", "a")])
