"""Per-visitor simulations: one visitor's actions must never change another visitor's state."""
import pytest
from fastapi.testclient import TestClient

from app import workspaces
from app.main import create_app

A, B = "visitor-aaaaaaaa", "visitor-bbbbbbbb"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "state.json"))


def fail(c, node, session=None, **kw):
    return c.post("/api/simulate/failure", params={"session": session} if session else None, json={"node_id": node, **kw})


def state(c, session=None):
    return c.get("/api/simulation/state", params={"at": 0, "mode": "none", **({"session": session} if session else {})}).json()


def failed(c, session=None):
    return sorted(n["node_id"] for n in state(c, session)["nodes"] if n["status"] == "FAILED")


def test_sessions_do_not_see_each_others_failures(client):
    assert fail(client, "sub_a", A).status_code == 201
    assert fail(client, "sub_b", B).status_code == 201
    assert failed(client, A) == ["sub_a"] and failed(client, B) == ["sub_b"]
    assert failed(client) == []                      # the shared default simulation is untouched


def test_reset_in_one_session_leaves_others_alone(client):
    fail(client, "sub_a", A); fail(client, "sub_b", B)
    assert client.post("/api/simulation/reset", params={"session": A}, json={}).status_code == 200
    assert failed(client, A) == [] and failed(client, B) == ["sub_b"]


def test_same_node_can_fail_in_two_sessions(client):
    assert fail(client, "sub_a", A).status_code == 201
    assert fail(client, "sub_a", B).status_code == 201     # not a duplicate: a different simulation
    assert fail(client, "sub_a", A).status_code == 409     # but still a duplicate within one session


def test_header_selects_a_session_like_the_query_parameter(client):
    client.post("/api/simulate/failure", headers={"X-GridSentry-Session": A}, json={"node_id": "sub_a"})
    assert failed(client, A) == ["sub_a"] and failed(client) == []


def test_revision_dispatch_history_audit_and_ai_are_scoped(client):
    fail(client, "sub_a", A, mode="dispatch")
    p = {"session": A}
    assert client.get("/api/simulation/revision", params=p).json()["revision"] == 1
    assert client.get("/api/simulation/revision").json()["revision"] == 0
    assert client.get("/api/dispatcher/assignments", params={**p, "at": 0, "mode": "dispatch"}).json()["targets"]
    assert client.get("/api/dispatcher/assignments", params={"at": 0, "mode": "dispatch"}).json()["targets"] == []
    assert len(client.get("/api/incidents/history", params=p).json()["entries"]) == 1
    assert client.get("/api/incidents/history").json()["entries"] == []
    assert len(client.get("/api/audit/incidents", params=p).json()["items"]) == 1
    assert client.get("/api/audit/incidents").json()["items"] == []
    ai = client.post("/api/ai/incident", params=p, json={"node_id": "sub_a"})
    assert ai.status_code == 200 and "Substation A" in ai.text
    other = client.post("/api/ai/incident", json={"node_id": "sub_a"}).text       # the default simulation has no failure
    assert "offline" not in other.lower()


@pytest.mark.parametrize("bad", ["short", "has space!!", "x" * 65, "../../etc/passwd", "a/b/c/d/e/f/g"])
def test_malformed_session_ids_are_rejected(client, bad):
    r = client.get("/api/simulation/state", params={"session": bad})
    assert r.status_code == 422 and "session id" in r.json()["detail"]


def test_a_session_survives_a_restart(tmp_path):
    first = TestClient(create_app(tmp_path / "s.json"))
    fail(first, "sub_a", A)
    again = TestClient(create_app(tmp_path / "s.json"))
    assert failed(again, A) == ["sub_a"] and failed(again) == []
    assert (tmp_path / f"s.{A}.json").exists()           # one file per session, inside the state directory


def test_evicting_an_idle_session_from_memory_loses_nothing(client, monkeypatch):
    monkeypatch.setattr(workspaces, "MAX_CACHED", 2)
    fail(client, "sub_a", A)
    for other in ("visitor-cccccccc", "visitor-dddddddd", "visitor-eeeeeeee"):
        state(client, other)
    assert A not in client.app.state.workspaces._cache
    assert failed(client, A) == ["sub_a"]                  # rebuilt from storage


def test_new_sessions_use_the_current_ai_model(client):
    class Model:
        model_id = "fake"
        def complete(self, system, prompt): return "{}"
    client.app.state.ai.model = Model()
    assert client.app.state.workspaces.get("visitor-ffffffff").ai.model is client.app.state.ai.model
