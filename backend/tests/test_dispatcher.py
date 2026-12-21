"""Tests for repair prioritization, crew assignment and the dispatcher API."""
import pytest
from fastapi.testclient import TestClient

from app.data.repository import JsonTopologyRepository
from app.engine.dispatch import build_run
from app.engine.prioritization import score_targets
from app.engine.propagation import build_graph
from app.main import create_app
from app.models.schemas import (AvailabilityChange, Crew, Dependency, Failure, InfraNode,
                                SimulationRecord, Topology, Weights)


def node(id, type="traffic_control", criticality=4, skill="electrical", repair=60, backup=None):
    return InfraNode(id=id, name=id, type=type, criticality=criticality, repair_skill=skill,
                     repair_min=repair, backup_duration_min=backup or {})


def dep(src, dst):
    return Dependency(source=src, destination=dst, dependency_type="power")


def crew(id, **capability):
    return Crew(id=id, name=id, x=0, y=0, speed_kmh=30, repair_capability=capability or {"electrical": 1.0})


def run_for(topo, *failed, mode="dispatch", **record):
    rec = SimulationRecord(failures=[Failure(node_id=n, failed_at=0) for n in failed], **record)
    return build_run(build_graph(topo), topo, rec, mode)


def jobs_at_zero(run):
    return {j.node_id: j.crew_id for j in run.jobs if j.start == 0}


def scores(topo, *failed, weights=Weights()):
    fs = [Failure(node_id=n, failed_at=0) for n in failed]
    return score_targets(build_graph(topo), fs, fs, [], topo.crews,
                         {c.id: (c.x, c.y) for c in topo.crews}, weights, 0)


# ---------------------------------------------------------------- skill matching

class TestSkillMatching:
    @pytest.mark.parametrize("target,expected", [
        ("sub_a", "crew_alpha"), ("tower_a", "crew_beta"), ("pump_4", "crew_gamma"),
        ("wtp", "crew_gamma"), ("hosp_a", "crew_delta")])
    def test_each_failure_gets_the_right_specialist(self, target, expected):
        assert jobs_at_zero(run_for(JsonTopologyRepository().load(), target)) == {target: expected}

    def test_unqualified_crew_is_never_assigned_even_if_free(self):
        topo = Topology(city="t", nodes=[node("a", skill="water")], edges=[], crews=[crew("sparky")])
        assert run_for(topo, "a").jobs == []

    def test_specialist_beats_an_equally_close_generalist(self):
        topo = Topology(city="t", nodes=[node("a")], edges=[],
                        crews=[crew("a_generalist", electrical=1.5), crew("z_specialist")])
        assert jobs_at_zero(run_for(topo, "a")) == {"a": "z_specialist"}

    def test_travel_time_is_considered(self):
        near, far = crew("z_near"), crew("a_far").model_copy(update={"x": 25})
        topo = Topology(city="t", nodes=[node("a")], edges=[], crews=[near, far])
        assert jobs_at_zero(run_for(topo, "a")) == {"a": "z_near"}

    def test_generalist_repair_takes_longer(self):
        topo = Topology(city="t", nodes=[node("a", repair=60)], edges=[], crews=[crew("g", electrical=1.5)])
        assert run_for(topo, "a").jobs[0].repair_min == 90


# ---------------------------------------------------------------- unavailable crews

class TestUnavailableCrews:
    topo = Topology(city="t", nodes=[node("a")], edges=[], crews=[crew("first"), crew("second", electrical=1.5)])

    def test_unavailable_crew_is_skipped(self):
        off = [AvailabilityChange(crew_id="first", available=False, at=0)]
        assert jobs_at_zero(run_for(self.topo, "a", availability=off)) == {"a": "second"}

    def test_no_job_when_every_crew_is_unavailable(self):
        off = [AvailabilityChange(crew_id=c, available=False, at=0) for c in ("first", "second")]
        assert run_for(self.topo, "a", availability=off).jobs == []

    def test_going_off_duty_mid_job_hands_the_job_over(self):
        run = run_for(self.topo, "a", availability=[AvailabilityChange(crew_id="first", available=False, at=20)])
        assert [(j.crew_id, j.start) for j in run.jobs] == [("first", 0), ("second", 20)]
        assert run.jobs[0].ended == 20

    def test_cancelled_job_does_not_repair_the_node(self):
        off = [AvailabilityChange(crew_id=c, available=False, at=20) for c in ("first", "second")]
        assert run_for(self.topo, "a", availability=off).active(700) != []

    def test_crew_coming_back_on_duty_picks_up_waiting_work(self):
        changes = [AvailabilityChange(crew_id=c, available=False, at=0) for c in ("first", "second")]
        changes.append(AvailabilityChange(crew_id="first", available=True, at=45))
        assert [(j.crew_id, j.start) for j in run_for(self.topo, "a", availability=changes).jobs] == [("first", 45)]


# ---------------------------------------------------------------- competing repair targets

class TestCompetingTargets:
    def city(self):
        """One root feeds a single hospital. The other feeds three ordinary facilities."""
        nodes = [node("feeds_hospital", "substation", 6), node("feeds_offices", "substation", 6),
                 node("hospital", "hospital", 10, backup={"power": 120})]
        nodes += [node(f"office_{i}", backup={"power": 120}) for i in range(3)]
        edges = [dep("feeds_hospital", "hospital")] + [dep("feeds_offices", f"office_{i}") for i in range(3)]
        return Topology(city="t", nodes=nodes, edges=edges, crews=[crew("only")])

    def test_hospital_dependency_outranks_more_numerous_ordinary_facilities(self):
        ranked = scores(self.city(), "feeds_hospital", "feeds_offices")
        assert [r.node_id for r in ranked] == ["feeds_hospital", "feeds_offices"]
        assert [len(r.protects) for r in ranked] == [1, 3]

    def test_weights_are_configurable(self):
        only_count = Weights(downstream=1, criticality=0, urgency=0, repair_duration=0, no_alternative=0, crew_fit=0)
        ranked = scores(self.city(), "feeds_hospital", "feeds_offices", weights=only_count)
        assert [r.node_id for r in ranked] == ["feeds_offices", "feeds_hospital"]

    def test_one_crew_takes_the_top_target_only(self):
        run = run_for(self.city(), "feeds_hospital", "feeds_offices")
        assert jobs_at_zero(run) == {"feeds_hospital": "only"}

    def test_second_target_is_picked_up_when_the_crew_is_free(self):
        first, second = run_for(self.city(), "feeds_hospital", "feeds_offices").jobs
        assert (second.node_id, second.start) == ("feeds_offices", first.done_at)

    def test_no_crew_ever_holds_two_jobs_at_once(self):
        topo = JsonTopologyRepository().load()
        run = run_for(topo, *sorted(n.id for n in topo.nodes))
        for t in range(0, 721):
            busy = [j.crew_id for j in run.jobs if j.active_at(t)]
            assert len(busy) == len(set(busy)), t

    def test_sooner_deadline_scores_higher_all_else_equal(self):
        nodes = [node("a"), node("b"), node("soon", backup={"power": 30}), node("later", backup={"power": 200})]
        topo = Topology(city="t", nodes=nodes, edges=[dep("a", "soon"), dep("b", "later")], crews=[crew("c")])
        assert [r.node_id for r in scores(topo, "a", "b")] == ["a", "b"]

    def test_shorter_repair_scores_higher_all_else_equal(self):
        topo = Topology(city="t", nodes=[node("slow", repair=200), node("quick", repair=30)], edges=[], crews=[crew("c")])
        assert [r.node_id for r in scores(topo, "slow", "quick")] == ["quick", "slow"]

    def test_target_with_a_working_alternative_scores_lower_on_that_factor(self):
        topo = Topology(city="t", nodes=[node("a"), node("spare"), node("x")], edges=[dep("a", "x"), dep("spare", "x")], crews=[crew("c")])
        factor = next(f for f in scores(topo, "a")[0].factors if f.key == "no_alternative")
        assert factor.value == 0

    def test_points_add_up_to_the_score(self):
        for r in scores(JsonTopologyRepository().load(), "sub_a", "sub_b", "data_center"):
            assert sum(f.points for f in r.factors) == pytest.approx(r.score, abs=0.4)


# ---------------------------------------------------------------- API, including reassignment

@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "state.json"))


def fail(c, node_id, at=0, mode="dispatch"):
    r = c.post("/api/simulate/failure", json={"node_id": node_id, "at": at, "mode": mode})
    assert r.status_code == 201, r.text


def view(c, at=0, mode="dispatch"):
    r = c.get("/api/dispatcher/assignments", params={"at": at, "mode": mode})
    assert r.status_code == 200
    return r.json()


def target(body, node_id):
    return next(t for t in body["targets"] if t["node_id"] == node_id)


def post(c, action, node_id, crew_id, at=0, mode="dispatch"):
    return c.post(f"/api/dispatcher/{action}", json={"node_id": node_id, "crew_id": crew_id, "at": at, "mode": mode})


class TestReassignment:
    def test_operator_can_replace_the_assigned_crew(self, client):
        fail(client, "sub_a")
        r = post(client, "reassign", "sub_a", "crew_delta", at=30)
        assert r.status_code == 200
        c = target(r.json(), "sub_a")["crew"]
        assert (c["crew_id"], c["manual"], c["repair_min"]) == ("crew_delta", True, 225)

    def test_previous_crew_is_released(self, client):
        fail(client, "sub_a")
        crews = {c["id"]: c for c in post(client, "reassign", "sub_a", "crew_delta", at=30).json()["crews"]}
        assert crews["crew_alpha"]["availability"] == "available"
        assert crews["crew_delta"]["current_assignment"] == "sub_a"

    def test_history_before_the_reassignment_is_unchanged(self, client):
        fail(client, "sub_a")
        before = view(client, at=29)
        post(client, "reassign", "sub_a", "crew_delta", at=30)
        assert {**view(client, at=29), "revision": 0} == {**before, "revision": 0}  # revision legitimately moves

    def test_moving_a_busy_crew_leaves_its_old_target_uncovered(self, client):
        fail(client, "hosp_a")
        fail(client, "sub_a")
        client.post("/api/dispatcher/recalculate", json={"crew_availability": {"crew_alpha": False}})
        body = view(client)
        held = next(t for t in body["targets"] if t["crew"] and t["crew"]["status"] != "suggested")
        other = next(t for t in body["targets"] if t["node_id"] != held["node_id"])
        assert held["crew"]["crew_id"] == "crew_delta"
        r = post(client, "reassign", other["node_id"], "crew_delta")
        assert r.status_code == 200
        assert target(r.json(), other["node_id"])["crew"]["crew_id"] == "crew_delta"
        assert target(r.json(), held["node_id"])["crew"] is None

    def test_reassigning_to_an_unqualified_crew_is_rejected(self, client):
        fail(client, "sub_a")
        r = post(client, "reassign", "sub_a", "crew_beta")
        assert r.status_code == 422 and "cannot repair" in r.json()["detail"]

    def test_reassigning_to_an_unavailable_crew_is_rejected(self, client):
        fail(client, "sub_a")
        client.post("/api/dispatcher/recalculate", json={"crew_availability": {"crew_delta": False}})
        assert post(client, "reassign", "sub_a", "crew_delta").status_code == 409

    def test_reassigning_to_the_same_crew_is_rejected(self, client):
        fail(client, "sub_a")
        assert post(client, "reassign", "sub_a", "crew_alpha").status_code == 409

    def test_reassign_with_nothing_to_change_points_to_assign(self, client):
        fail(client, "sub_a", mode="none")
        r = post(client, "reassign", "sub_a", "crew_alpha", mode="none")
        assert r.status_code == 409 and "/assign" in r.json()["detail"]


class TestAssign:
    def test_manual_mode_only_suggests_until_the_operator_assigns(self, client):
        fail(client, "sub_a", mode="none")
        assert target(view(client, mode="none"), "sub_a")["crew"]["status"] == "suggested"
        r = post(client, "assign", "sub_a", "crew_alpha", mode="none")
        assert r.status_code == 201
        assert target(r.json(), "sub_a")["crew"]["status"] in {"en_route", "repairing"}

    def test_manual_assignment_repairs_the_node(self, client):
        fail(client, "sub_a", mode="none")
        done = target(post(client, "assign", "sub_a", "crew_alpha", mode="none").json(), "sub_a")["crew"]["completion_at"]
        state = client.get("/api/simulation/state", params={"at": done, "mode": "none"}).json()
        assert state["incidents"] == []

    def test_assigning_over_an_existing_crew_points_to_reassign(self, client):
        fail(client, "sub_a")
        r = post(client, "assign", "sub_a", "crew_delta")
        assert r.status_code == 409 and "reassign" in r.json()["detail"]

    def test_same_crew_cannot_be_assigned_to_two_jobs(self, client):
        fail(client, "sub_a", mode="none")
        fail(client, "sub_b", mode="none")
        assert post(client, "assign", "sub_a", "crew_alpha", mode="none").status_code == 201
        r = post(client, "assign", "sub_b", "crew_alpha", mode="none")
        assert r.status_code == 409 and "already working on" in r.json()["detail"]

    def test_suggestions_do_not_double_book_a_crew(self, client):
        fail(client, "sub_a", mode="none")
        fail(client, "sub_b", mode="none")
        suggested = [t["crew"]["crew_id"] for t in view(client, mode="none")["targets"] if t["crew"]]
        assert len(suggested) == len(set(suggested)) == 2

    def test_cannot_assign_to_a_node_that_has_not_failed(self, client):
        assert post(client, "assign", "sub_a", "crew_alpha").status_code == 409

    @pytest.mark.parametrize("node_id,crew_id", [("nope", "crew_alpha"), ("sub_a", "nope")])
    def test_unknown_ids(self, client, node_id, crew_id):
        assert post(client, "assign", node_id, crew_id).status_code == 404


class TestRecalculate:
    def test_new_failure_changes_the_ranking(self, client):
        fail(client, "tower_b")
        assert [t["node_id"] for t in view(client)["targets"]] == ["tower_b"]
        fail(client, "data_center")
        assert len(view(client)["targets"]) == 2

    def test_restoration_removes_the_target_and_frees_the_crew(self, client):
        fail(client, "sub_a")
        client.post("/api/simulate/restore", json={"node_id": "sub_a", "at": 20, "mode": "dispatch"})
        body = view(client, at=20)
        assert body["targets"] == []
        assert all(c["availability"] == "available" for c in body["crews"])

    def test_weights_persist(self, client):
        w = {"downstream": 1, "criticality": 0, "urgency": 0, "repair_duration": 0, "no_alternative": 0, "crew_fit": 0}
        assert client.post("/api/dispatcher/recalculate", json={"weights": w}).status_code == 200
        assert view(client)["weights"] == w

    @pytest.mark.parametrize("weights", [
        {"downstream": 0, "criticality": 0, "urgency": 0, "repair_duration": 0, "no_alternative": 0, "crew_fit": 0},
        {"criticality": -1}, {"vibes": 1}])
    def test_invalid_weights_are_rejected(self, client, weights):
        assert client.post("/api/dispatcher/recalculate", json={"weights": weights}).status_code == 422

    def test_every_target_is_explained(self, client):
        fail(client, "sub_a")
        t = target(view(client), "sub_a")
        assert t["summary"].startswith("Priority") and len(t["reasons"]) == 3
        assert {f["key"] for f in t["factors"]} == set(Weights.model_fields)
        assert all(f["detail"] for f in t["factors"]) and t["infrastructure_protected"]

    def test_same_input_gives_byte_identical_output(self, tmp_path):
        out = []
        for name in ("one.json", "two.json"):
            c = TestClient(create_app(tmp_path / name))
            for n in ("sub_a", "data_center", "pump_5"):
                fail(c, n)
            out.append(c.get("/api/dispatcher/assignments?at=75").content)
        assert out[0] == out[1]
