"""The failure timeline must be the engine's own account of the cascade, consistent with /state."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def c(tmp_path):
    return TestClient(create_app(tmp_path / "s.json"))


def fail(c, node, at=0, mode="dispatch"):
    assert c.post("/api/simulate/failure", json={"node_id": node, "at": at, "mode": mode}).status_code == 201


def timeline(c, mode="dispatch"):
    return c.get("/api/simulation/timeline", params={"mode": mode}).json()


def state(c, at, mode="dispatch"):
    return {n["node_id"]: n for n in c.get("/api/simulation/state", params={"at": at, "mode": mode}).json()["nodes"]}


def test_empty_without_failures(c):
    assert timeline(c)["entries"] == []


def test_carries_the_revision_and_is_sorted(c):
    fail(c, "sub_a")
    t = timeline(c)
    assert t["revision"] == c.get("/api/simulation/revision").json()["revision"]
    times = [e["t"] for e in t["entries"]]
    assert times == sorted(times)


def test_root_failure_comes_first_and_risks_follow_at_the_same_minute(c):
    fail(c, "sub_a", at=10)
    e = timeline(c)["entries"]
    assert (e[0]["kind"], e[0]["node_id"], e[0]["t"]) == ("failure", "sub_a", 10)
    direct = [x for x in e if x["kind"] == "risk" and x["cause_node_id"] == "sub_a"]
    assert {x["node_id"] for x in direct} == {"pump_4", "tower_a", "tower_b", "traffic"}
    assert all(x["t"] == 10 for x in direct)


def test_cascade_failure_times_match_the_state_endpoint(c):
    fail(c, "sub_a", mode="none")     # nobody repairs, so every prediction comes true
    for e in (x for x in timeline(c, "none")["entries"] if x["kind"] == "cascade_failure"):
        before, after = state(c, e["t"] - 1, "none")[e["node_id"]], state(c, e["t"], "none")[e["node_id"]]
        assert after["status"] == "FAILED" and after["fails_at"] == e["t"]
        assert before["status"] == "AT_RISK"


def test_risk_entries_agree_with_engine_prediction_and_level(c):
    fail(c, "sub_a", mode="none")
    for e in (x for x in timeline(c, "none")["entries"] if x["kind"] == "risk" and x["cause_node_id"] == "sub_a"):
        node = state(c, e["t"], "none")[e["node_id"]]
        assert e["predicted_failure_at"] == node["fails_at"]
        assert e["severity"] in {"Low", "Moderate", "High", "Critical"}


def test_repair_ends_the_cascade_and_dependents_recover(c):
    fail(c, "sub_a")
    e = timeline(c)["entries"]
    done = next(x for x in e if x["kind"] == "repair_complete")
    assert done["node_id"] == "sub_a"
    recovered = [x for x in e if x["kind"] == "recovered"]
    assert recovered and all(x["t"] == done["t"] for x in recovered)
    # A node that is repaired in time never gets a failure entry.
    assert not [x for x in e if x["kind"] == "cascade_failure" and x["t"] >= done["t"]]
    assert all(n["status"] == "OPERATIONAL" for n in state(c, done["t"]).values())


def test_crew_moments_exist_only_when_crews_are_working(c):
    fail(c, "sub_a", mode="none")
    assert not [x for x in timeline(c, "none")["entries"] if x["kind"].startswith("crew")]
    kinds = {x["kind"] for x in timeline(c, "dispatch")["entries"]}
    assert {"crew_dispatched", "crew_arrived", "repair_complete"} <= kinds


def test_operator_restore_is_labelled_as_such(c):
    fail(c, "sub_a", mode="none")
    c.post("/api/simulate/restore", json={"node_id": "sub_a", "at": 30, "mode": "none"})
    e = timeline(c, "none")["entries"]
    assert any(x["kind"] == "restored" and x["t"] == 30 for x in e)
    assert not any(x["kind"] == "cascade_failure" and x["t"] > 30 for x in e)


def test_backup_resupply_moves_the_failure_later(c):
    fail(c, "sub_a", mode="none")
    first = {x["node_id"]: x["t"] for x in timeline(c, "none")["entries"] if x["kind"] == "cascade_failure"}
    c.post("/api/simulate/restore", json={"node_id": "traffic", "at": 20, "mode": "none", "backup_minutes": 120})
    e = timeline(c, "none")["entries"]
    assert any(x["kind"] == "backup_restored" and x["node_id"] == "traffic" for x in e)
    later = {x["node_id"]: x["t"] for x in e if x["kind"] == "cascade_failure"}
    assert later["traffic"] > first["traffic"]


def test_is_deterministic_and_read_only(c):
    fail(c, "sub_a")
    before = c.get("/api/simulation/revision").json()
    assert timeline(c) == timeline(c)
    assert c.get("/api/simulation/revision").json() == before


def test_rejects_unknown_mode(c):
    assert c.get("/api/simulation/timeline", params={"mode": "bogus"}).status_code == 422
