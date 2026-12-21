"""Properties the whole application relies on: one shared state, and a log of what happened."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def c(tmp_path):
    return TestClient(create_app(tmp_path / "s.json"))


def fail(c, node, **kw):
    return c.post("/api/simulate/failure", json={"node_id": node, **kw})


def test_every_response_carries_the_same_revision(c):
    r0 = c.get("/api/simulation/revision").json()["revision"]
    fail(c, "sub_a")
    r1 = c.get("/api/simulation/revision").json()["revision"]
    assert r1 == r0 + 1
    assert c.get("/api/simulation/state").json()["revision"] == r1
    assert c.get("/api/dispatcher/assignments").json()["revision"] == r1
    assert c.get("/api/incidents/history").json()["revision"] == r1


def test_reads_do_not_change_the_revision(c):
    fail(c, "sub_a")
    before = c.get("/api/simulation/revision").json()
    for path in ["/api/simulation/state", "/api/dispatcher/assignments", "/api/simulation/forecast", "/api/incidents/history", "/api/incidents"]:
        c.get(path)
    c.post("/api/ai/chat", json={"question": "What happens if Substation B fails?"})
    assert c.get("/api/simulation/revision").json() == before


def test_every_command_changes_the_revision(c):
    seen = {c.get("/api/simulation/revision").json()["revision"]}
    for call in [lambda: fail(c, "sub_a"),
                 lambda: c.post("/api/dispatcher/assign", json={"node_id": "sub_a", "crew_id": "crew_alpha", "at": 10, "mode": "none"}),
                 lambda: c.post("/api/dispatcher/recalculate", json={"crew_availability": {"crew_beta": False}}),
                 lambda: c.post("/api/simulate/restore", json={"node_id": "sub_a", "at": 20}),
                 lambda: c.post("/api/simulation/reset", json={})]:
        assert call().status_code in (200, 201)
        seen.add(c.get("/api/simulation/revision").json()["revision"])
    assert len(seen) == 6


def test_history_logs_active_and_restored_incidents(c):
    fail(c, "sub_a"); fail(c, "data_center", at=30)
    c.post("/api/simulate/restore", json={"node_id": "sub_a", "at": 60})
    h = c.get("/api/incidents/history").json()
    by = {e["node_id"]: e for e in h["entries"]}
    assert by["sub_a"]["status"] == "restored" and by["sub_a"]["resolved_at"] == 60
    assert by["data_center"]["status"] == "active" and by["data_center"]["resolved_at"] is None
    assert by["sub_a"]["total_affected"] == 8 and "Emergency Response Center" in by["sub_a"]["affected"]
    assert by["sub_a"]["severity"] in {"Low", "Moderate", "High", "Critical"}


def test_history_survives_reset_and_marks_open_incidents_cleared(c):
    fail(c, "sub_a")
    c.post("/api/simulation/reset", json={})
    fail(c, "pump_4")
    h = c.get("/api/incidents/history").json()
    assert h["run"] == 2
    assert [(e["node_id"], e["run"], e["status"]) for e in h["entries"]] == [("pump_4", 2, "active"), ("sub_a", 1, "cleared")]
    assert c.get("/api/simulation/state").json()["incidents"][0]["failed_node"] == "pump_4"  # live state starts clean


def test_history_after_restart(tmp_path):
    a = TestClient(create_app(tmp_path / "s.json")); fail(a, "sub_a")
    b = TestClient(create_app(tmp_path / "s.json"))
    assert len(b.get("/api/incidents/history").json()["entries"]) == 1


def test_duplicate_and_invalid_requests_leave_the_revision_alone(c):
    fail(c, "sub_a")
    before = c.get("/api/simulation/revision").json()
    assert fail(c, "sub_a").status_code == 409
    assert fail(c, "no_such_node").status_code == 404
    assert c.post("/api/simulate/restore", json={"node_id": "sub_b"}).status_code == 409
    assert c.post("/api/dispatcher/assign", json={"node_id": "sub_a", "crew_id": "nobody"}).status_code == 404
    assert c.get("/api/simulation/revision").json() == before


def test_all_views_agree_after_each_change(c):
    """The graph, metrics, incidents, alerts, dispatcher and AI context are all derived from one record."""
    for node in ["sub_a", "wtp", "data_center"]:
        fail(c, node, at=15)
        st = c.get("/api/simulation/state?at=100&mode=dispatch").json()
        dp = c.get("/api/dispatcher/assignments?at=100&mode=dispatch").json()
        m = st["metrics"]
        assert m["failed"] == sum(n["status"] == "FAILED" for n in st["nodes"])
        assert m["at_risk"] == sum(n["status"] == "AT_RISK" for n in st["nodes"])
        assert len(st["alerts"]) == m["failed"] + m["at_risk"]
        direct = {n["node_id"] for n in st["nodes"] if n["origin"] == "direct"}
        assert {i["failed_node"] for i in st["incidents"]} >= direct & {t["node_id"] for t in dp["targets"]}
        assert {t["node_id"] for t in dp["targets"]} == direct
        assert st["revision"] == dp["revision"]
