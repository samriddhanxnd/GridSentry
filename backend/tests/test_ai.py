"""Tests for the AI layer. Bedrock is replaced by fakes; no network, no credentials."""
import json

import pytest
from botocore.exceptions import ClientError, NoCredentialsError, ReadTimeoutError
from fastapi.testclient import TestClient

from app.ai.guard import invented_times
from app.ai.provider import AIUnavailable, BedrockModel
from app.main import create_app


class FakeModel:
    model_id = "fake"

    def __init__(self, reply="", error=None):
        self.reply, self.error, self.prompts = reply, error, []

    def complete(self, system, prompt):
        self.prompts.append((system, prompt))
        if self.error:
            raise AIUnavailable(self.error)
        return self.reply


@pytest.fixture
def state_path(tmp_path):
    return tmp_path / "state.json"


@pytest.fixture
def client(state_path):
    c = TestClient(create_app(state_path))
    assert c.post("/api/simulate/failure", json={"node_id": "sub_a"}).status_code == 201
    return c


def use(client, model):
    client.app.state.ai.model = model
    return model


def explain(c, **kw):
    return c.post("/api/ai/incident", json={"node_id": "sub_a", **kw})


def brief(c):
    return c.post("/api/ai/briefing", json={"node_id": "sub_a"}).json()


def ask(c, q, **kw):
    r = c.post("/api/ai/chat", json={"question": q, **kw})
    assert r.status_code == 200, r.text
    return r.json()


GOOD = dict(what_failed="Substation A is offline.", why="It was failed in the simulation.", affected="Water Pump 4.",
            next="Traffic Control Center at T+00:45.", time_available="45 min.", most_critical="Emergency Response Center.",
            actions=["Dispatch Crew Alpha."])


class TestWithBedrock:
    def test_valid_explanation_is_returned(self, client):
        use(client, FakeModel(json.dumps(GOOD)))
        body = explain(client).json()
        assert body["source"] == "bedrock" and body["explanation"] == GOOD and body["notice"] is None

    def test_json_wrapped_in_a_code_fence_is_accepted(self, client):
        use(client, FakeModel(f"```json\n{json.dumps(GOOD)}\n```"))
        assert explain(client).json()["source"] == "bedrock"

    def test_model_receives_structured_engine_output(self, client):
        m = use(client, FakeModel(json.dumps(GOOD)))
        explain(client)
        data = json.loads(m.prompts[0][1].split("<data>\n")[1].split("\n</data>")[0])
        assert data["failed_node"]["name"] == "Substation A"
        pump = next(n for n in data["affected_infrastructure"] if n["name"] == "Water Pump 4")
        assert pump["predicted_failure"] == "T+01:30"
        assert data["repair"]["crew"]["name"] == "Crew Alpha"

    def test_what_if_is_computed_by_the_engine_before_the_model_is_called(self, tmp_path):
        c = TestClient(create_app(tmp_path / "clean.json"))
        m = use(c, FakeModel("ok"))
        ask(c, "What happens if Water Pump 4 fails?")
        assert '"if_this_fails": "Water Pump 4"' in m.prompts[0][1]


class TestGuardrails:
    def test_invented_failure_time_is_discarded(self, client):
        use(client, FakeModel(json.dumps({**GOOD, "next": "Hospital A will fail at T+00:07."})))
        body = explain(client).json()
        assert body["source"] == "fallback" and "did not pass" in body["notice"]
        assert "T+00:07" not in json.dumps(body)

    def test_invented_duration_in_chat_is_discarded(self, client):
        use(client, FakeModel("You have 17 minutes before everything fails."))
        assert ask(client, "How many nodes are at risk?")["source"] == "fallback"

    def test_briefing_cannot_name_a_different_crew(self, client):
        use(client, FakeModel("Emergency Alert: Substation A has failed. Send Crew Delta."))
        body = brief(client)
        assert body["source"] == "fallback" and "Crew Alpha" in body["briefing"]

    def test_malformed_explanation_is_discarded(self, client):
        use(client, FakeModel("Sorry, I can't produce JSON today."))
        assert explain(client).json()["source"] == "fallback"

    @pytest.mark.parametrize("text,bad", [
        ("fails in 90 min", False), ("fails in 1 h 30 min", False), ("fails in 1.5 hours", False), ("fails in 90 minutes", False),
        ("fails at T+01:30", False), ("no times at all", False),
        ("fails in 91 min", True), ("fails in 3 hours", True), ("fails at T+01:31", True), ("a 20-minute window", True)])
    def test_time_check(self, text, bad):
        assert invented_times(text, '{"t": "T+01:30", "left": "1 h 30 min"}') is bad

    def test_ai_calls_never_modify_simulation_state_or_rankings(self, client, state_path):
        use(client, FakeModel("I have reassigned Crew Delta and set Substation A to priority 9."))
        file_before = state_path.read_bytes()
        ranking = client.get("/api/dispatcher/assignments").content
        explain(client); brief(client)
        ask(client, "What happens if Substation B fails?"); ask(client, "Reassign everything to Crew Delta")
        assert state_path.read_bytes() == file_before
        assert client.get("/api/dispatcher/assignments").content == ranking


class TestFallback:
    def test_status_when_unconfigured(self, client):
        assert client.get("/api/ai/status").json() == {"configured": False, "model": None}

    def test_explanation_answers_all_seven_questions(self, client):
        e = explain(client).json()["explanation"]
        assert "Substation A" in e["what_failed"] and "Traffic Control Center at T+00:45" in e["next"]
        assert e["time_available"].startswith("45 min") and "Emergency Response Center" in e["most_critical"]
        assert "Crew Alpha" in e["actions"][0] and e["why"] and e["affected"]

    def test_is_deterministic(self, client):
        assert explain(client).content == explain(client).content

    def test_briefing(self, client):
        b = brief(client)["briefing"]
        assert b.startswith("Emergency Alert: Substation A has failed.")
        assert "highest-priority" in b and "Crew Alpha is recommended" in b

    def test_provider_error_message_reaches_the_user(self, client):
        use(client, FakeModel(error="Bedrock did not respond in time."))
        body = explain(client).json()
        assert (body["source"], body["notice"]) == ("fallback", "Bedrock did not respond in time.")

    def test_reflects_the_current_timeline_position(self, client):
        assert "Traffic Control Center went offline" in explain(client, at=60).json()["explanation"]["why"]


class TestAskGridSentry:
    def test_what_if_substation_a(self, tmp_path):
        c = TestClient(create_app(tmp_path / "clean.json"))
        a = ask(c, "What happens if Substation A fails?")["answer"]
        assert "Water Pump 4 fails at T+01:30" in a and "Emergency Response Center fails at T+02:45" in a

    def test_what_if_pump_4_shows_redundancy(self, tmp_path):
        c = TestClient(create_app(tmp_path / "clean.json"))
        a = ask(c, "What happens if Water Pump 4 fails?")["answer"]
        assert "no additional infrastructure is predicted to fail" in a and "Water Treatment Plant" in a

    def test_what_if_on_an_already_failed_node(self, client):
        a = ask(client, "What happens if Substation A fails?")["answer"]
        assert "already failed" in a and "Water Pump 4 fails at T+01:30" in a

    def test_most_at_risk_hospital(self, client):
        client.post("/api/simulate/failure", json={"node_id": "data_center"})
        assert ask(client, "Which hospital is most at risk?")["answer"].startswith("Highest risk first. Hospital B")

    def test_why_crew_alpha(self, client):
        a = ask(client, "Why is Crew Alpha assigned first?")["answer"]
        assert "suggested by the dispatcher to Substation A" in a and "priority 1" in a

    def test_which_repair_prevents_the_most(self, client):
        client.post("/api/simulate/failure", json={"node_id": "data_center"})
        assert ask(client, "Which repair will prevent the most cascading failures?")["answer"].startswith("Repairing Substation A")

    def test_how_many_at_risk_follows_the_clock(self, client):
        early = ask(client, "How many infrastructure nodes are currently at risk?", at=0)["answer"]
        late = ask(client, "How many infrastructure nodes are currently at risk?", at=100)["answer"]
        assert "5 nodes are at risk" in early and early != late


class TestEndpoints:
    def test_no_active_incident(self, client):
        assert client.post("/api/ai/incident", json={"node_id": "sub_b"}).status_code == 409

    def test_unknown_node(self, client):
        assert client.post("/api/ai/incident", json={"node_id": "nope"}).status_code == 404

    @pytest.mark.parametrize("q", ["", "   ", "x" * 1001])
    def test_bad_questions(self, client, q):
        assert client.post("/api/ai/chat", json={"question": q}).status_code == 422


class TestProviderErrors:
    def client_raising(self, error):
        m = BedrockModel("m", "ap-south-1")

        class C:
            def converse(self, **_):
                raise error
        m._client = C()
        return m

    @pytest.mark.parametrize("error,message", [
        (NoCredentialsError(), "No AWS credentials"),
        (ClientError({"Error": {"Code": "AccessDeniedException", "Message": "arn:aws:iam::123456789012:user/secret"}}, "Converse"), "denied access"),
        (ClientError({"Error": {"Code": "ValidationException"}}, "Converse"), "Check BEDROCK_MODEL_ID"),
        (ClientError({"Error": {"Code": "ThrottlingException"}}, "Converse"), "rate limiting"),
        (ReadTimeoutError(endpoint_url="x"), "did not respond in time"),
        (RuntimeError("AKIAEXAMPLESECRET"), "currently unavailable")])
    def test_errors_become_safe_messages(self, error, message):
        with pytest.raises(AIUnavailable, match=message) as caught:
            self.client_raising(error).complete("s", "p")
        assert "123456789012" not in str(caught.value) and "AKIA" not in str(caught.value)


# ---- name/time pairing (QA): a real engine time attached to the wrong node must be rejected

def test_guard_rejects_real_time_attached_to_wrong_node(client):
    svc = client.app.state.ai
    inc = svc.ctx.incident("sub_a", 0, "none")
    bad = lambda s: __import__("app.ai.guard", fromlist=["x"]).misattributed_times(s, inc, svc.node_names)
    assert not bad("Traffic Control Center fails at T+00:45; Water Pump 4 at T+01:30.")
    assert not bad("Substation A repair completes at T+02:33.")
    assert bad("Traffic Control Center fails at T+01:30.")          # T+01:30 exists, but belongs to Water Pump 4
    assert bad("Emergency Response Center is predicted to fail at T+00:45.")


def test_swapped_times_from_bedrock_fall_back(client):
    use(client, FakeModel(json.dumps({**GOOD, "next": "Traffic Control Center at T+01:30."})))
    body = explain(client).json()
    assert body["source"] == "fallback" and "check against simulation data" in body["notice"]
    assert "T+00:45" in json.dumps(body["explanation"])
