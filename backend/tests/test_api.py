"""Contract tests for the REST endpoints."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "state.json"))


def fail(c, node_id, at=0, mode="none"):
    return c.post("/api/simulate/failure", json={"node_id": node_id, "at": at, "mode": mode})


def restore(c, node_id, at=0, **kw):
    return c.post("/api/simulate/restore", json={"node_id": node_id, "at": at, **kw})


def nodes(c, at, mode="none"):
    r = c.get("/api/simulation/state", params={"at": at, "mode": mode})
    assert r.status_code == 200
    return {n["node_id"]: n for n in r.json()["nodes"]}


def test_infrastructure(client):
    body = client.get("/api/infrastructure").json()
    assert len(body["nodes"]) == 12 and len(body["edges"]) == 14
    assert {"source", "destination", "dependency_type", "strength", "redundancy_group"} <= body["edges"][0].keys()


def test_failure_response_has_the_full_report(client):
    r = fail(client, "sub_a")
    assert r.status_code == 201
    b = r.json()
    assert b["failed_node"] == "sub_a"
    assert set(b["directly_affected"]) == {"pump_4", "tower_a", "tower_b", "traffic"}
    assert set(b["indirectly_affected"]) == {"wtp", "erc", "hosp_a", "hosp_b"}
    assert b["total_affected"] == 8 == len(b["risk_scores"])
    assert b["estimated_failure_times"]["pump_4"] == 90
    assert b["estimated_failure_times"]["erc"] == 165
    assert b["estimated_failure_times"]["wtp"] is None
    assert "erc" in b["critical_infrastructure_at_risk"]
    assert b["severity"] in {"Low", "Moderate", "High", "Critical"}


def test_affected_nodes_are_in_dependency_order(client):
    ids = [n["node_id"] for n in fail(client, "sub_a").json()["affected_nodes"]]
    edges = client.get("/api/infrastructure").json()["edges"]
    for e in edges:
        if e["source"] in ids and e["destination"] in ids:
            assert ids.index(e["source"]) < ids.index(e["destination"])


def test_simulated_time(client):
    fail(client, "sub_a")
    assert nodes(client, 89)["pump_4"]["status"] == "AT_RISK"
    assert nodes(client, 89)["pump_4"]["minutes_remaining"] == 1
    assert nodes(client, 90)["pump_4"]["status"] == "FAILED"


def test_restoring_the_root_before_the_deadline_cancels_predictions(client):
    fail(client, "sub_a")
    r = restore(client, "sub_a", at=60)
    assert r.status_code == 200 and r.json()["action"] == "node_restored"
    assert all(n["status"] == "OPERATIONAL" for n in nodes(client, 90).values())
    assert nodes(client, 59)["pump_4"]["status"] == "AT_RISK"  # history is preserved


def test_restoring_backup_before_the_deadline_updates_the_prediction(client):
    fail(client, "sub_a")
    r = restore(client, "pump_4", at=60, backup_minutes=120)
    assert r.status_code == 200 and r.json()["action"] == "backup_restored"
    assert nodes(client, 120)["pump_4"]["status"] == "AT_RISK"
    assert nodes(client, 120)["pump_4"]["fails_at"] == 180
    assert nodes(client, 59)["pump_4"]["fails_at"] == 90  # not known before it happened


def test_backup_cannot_be_restored_after_the_node_failed(client):
    fail(client, "sub_a")
    assert restore(client, "pump_4", at=95, backup_minutes=120).status_code == 409


def test_multiple_simultaneous_incidents(client):
    fail(client, "pump_4")
    fail(client, "pump_5")
    incidents = client.get("/api/incidents").json()["incidents"]
    assert [i["failed_node"] for i in incidents] == ["pump_4", "pump_5"]
    assert all(i["estimated_failure_times"]["wtp"] == 90 for i in incidents)


def test_dispatch_mode_closes_a_failure_when_the_crew_finishes(client):
    fail(client, "data_center")
    view = client.get("/api/dispatcher/assignments").json()
    done = view["targets"][0]["crew"]["completion_at"]
    assert nodes(client, done - 1, "dispatch")["data_center"]["status"] == "FAILED"
    assert nodes(client, done, "dispatch")["data_center"]["status"] == "OPERATIONAL"
    assert nodes(client, done, "none")["data_center"]["status"] == "FAILED"


def test_recovery_status(client):
    fail(client, "sub_a")
    assert nodes(client, 0)["sub_a"]["recovery_status"] == "AWAITING_CREW"
    assert nodes(client, 0, "dispatch")["sub_a"]["recovery_status"] == "CREW_EN_ROUTE"
    assert nodes(client, 60, "dispatch")["sub_a"]["recovery_status"] == "UNDER_REPAIR"
    assert nodes(client, 60)["pump_4"]["recovery_status"] == "WAITING_ON_UPSTREAM"


@pytest.mark.parametrize("call,status", [
    (lambda c: fail(c, "nope"), 404),
    (lambda c: fail(c, "sub_a", at=-1), 422),
    (lambda c: restore(c, "sub_a"), 409),
    (lambda c: restore(c, "sub_a", backup_minutes=0), 422),
    (lambda c: c.get("/api/simulation/state?mode=magic"), 422),
    (lambda c: c.post("/api/simulation/reset", json={"scenario_id": "nope"}), 404),
])
def test_errors(client, call, status):
    assert call(client).status_code == status


def test_failing_a_failed_node_is_a_conflict(client):
    assert fail(client, "sub_a").status_code == 201
    assert fail(client, "sub_a").status_code == 409


def test_reset(client):
    fail(client, "sub_a")
    r = client.post("/api/simulation/reset")
    assert r.status_code == 200 and r.json()["incidents"] == []


def test_state_survives_a_restart(tmp_path):
    p = tmp_path / "s.json"
    fail(TestClient(create_app(p)), "sub_b")
    assert nodes(TestClient(create_app(p)), 0)["sub_b"]["status"] == "FAILED"


def test_same_input_gives_byte_identical_output(tmp_path):
    outputs = []
    for name in ("one.json", "two.json"):
        c = TestClient(create_app(tmp_path / name))
        fail(c, "sub_a")
        fail(c, "data_center", at=30)
        restore(c, "pump_4", at=60, backup_minutes=120)
        outputs.append(c.get("/api/simulation/state?at=150&mode=dispatch").content)
    assert outputs[0] == outputs[1]


def test_unexpected_error_is_a_json_500_that_the_browser_is_allowed_to_read(tmp_path):
    """A 500 without CORS headers looks like a network failure to the browser, so the UI would say 'offline'."""
    app = create_app(tmp_path / "s.json")
    app.state.simulation.infrastructure = lambda: (_ for _ in ()).throw(RuntimeError("secret internal detail"))
    r = TestClient(app, raise_server_exceptions=False).get("/api/infrastructure", headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 500 and r.json() == {"detail": "Something went wrong on the server."}
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "secret" not in r.text
