"""
DynamoDB backend, tested against moto's in-memory DynamoDB. No AWS account or credentials involved.

The important property: the same operations give the same API answers whether state lives in a
JSON file or in DynamoDB, so the business logic does not depend on the storage.
"""
import json

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from moto import mock_aws

from app.data.dynamo import repositories as dr
from app.data.dynamo.schema import TABLES, create_tables
from app.data.errors import StorageError, WriteConflict
from app.data.repository import JsonStateRepository, JsonTopologyRepository
from app.deploy import seed as seeder
from app.main import create_app
from app.models import schemas as s
from app.settings import ConfigError, Settings

PREFIX = "T-"


@pytest.fixture
def aws():
    with mock_aws():
        yield


@pytest.fixture
def settings(aws):
    cfg = Settings(storage="dynamodb", table_prefix=PREFIX, region="ap-south-1")
    resource = dr.dynamo_resource(cfg)
    create_tables(resource, PREFIX)
    seeder.seed(resource, cfg, JsonTopologyRepository().load())
    return cfg


@pytest.fixture
def table(settings):
    resource = dr.dynamo_resource(settings)
    return lambda logical: resource.Table(PREFIX + logical)


@pytest.fixture
def dyn(settings):
    return TestClient(create_app(settings=settings))


@pytest.fixture
def local(tmp_path):
    return TestClient(create_app(tmp_path / "s.json"))


# ---------------------------------------------------------------- topology

def test_topology_round_trips_exactly(settings):
    from_dynamo = dr.DynamoTopologyRepository(settings).load()
    assert from_dynamo.model_dump() == JsonTopologyRepository().load().model_dump()


def test_dependencies_of_a_node_use_the_destination_index(settings):
    into = dr.DynamoTopologyRepository(settings).edges_into("erc")
    expected = [e for e in JsonTopologyRepository().load().edges if e.destination == "erc"]
    assert sorted((e.source, e.dependency_type) for e in into) == sorted((e.source, e.dependency_type) for e in expected)


def test_missing_topology_tells_you_how_to_load_it(aws):
    cfg = Settings(storage="dynamodb", table_prefix=PREFIX, region="ap-south-1")
    create_tables(dr.dynamo_resource(cfg), PREFIX)
    with pytest.raises(StorageError, match="app.deploy.seed"):
        create_app(settings=cfg)


def test_missing_tables_are_reported_without_internals(aws):
    cfg = Settings(storage="dynamodb", table_prefix="Nope-", region="ap-south-1")
    with pytest.raises(StorageError, match="table was not found") as e:
        create_app(settings=cfg)
    assert "arn:" not in str(e.value)


def test_seed_is_repeatable_and_prunes(settings, table):
    resource = dr.dynamo_resource(settings)
    topo = JsonTopologyRepository().load()
    table("InfrastructureNodes").put_item(Item={"topology_id": settings.topology_id, "node_id": "ghost", "seq": 99})
    seeder.seed(resource, settings, topo)
    seeder.seed(resource, settings, topo)
    ids = {i["node_id"] for i in table("InfrastructureNodes").scan()["Items"]}
    assert "ghost" not in ids and len(ids) == len(topo.nodes) + 1  # + the #META row


def test_seed_rejects_a_broken_topology(settings):
    topo = JsonTopologyRepository().load()
    topo.edges[0].destination = "nowhere"
    with pytest.raises(ValueError, match="unknown node"):
        seeder.topology_rows("x", topo)


# ---------------------------------------------------------------- repository contract, both backends

@pytest.fixture(params=["local", "dynamodb"])
def repo(request, tmp_path, aws):
    if request.param == "local":
        return JsonStateRepository(tmp_path / "s.json")
    cfg = Settings(storage="dynamodb", table_prefix=PREFIX, region="ap-south-1")
    create_tables(dr.dynamo_resource(cfg), PREFIX)
    return dr.DynamoStateRepository(cfg)


def test_empty_store_loads_a_blank_record(repo):
    r = repo.load()
    assert (r.rev, r.run, r.failures) == (0, 1, []) and repo.revision() == 0


def test_save_then_load(repo):
    r = repo.load()
    r.failures = [s.Failure(node_id="sub_a", failed_at=0)]
    r.weights = s.Weights(downstream=0.5, criticality=0.1, urgency=0.1, repair_duration=0.1, no_alternative=0.1, crew_fit=0.1)
    repo.save(r)
    assert r.rev == 1 and repo.revision() == 1
    again = repo.load()
    assert again.model_dump() == r.model_dump()


def test_revision_counts_saves(repo):
    for i in range(3):
        repo.save(repo.load())
    assert repo.revision() == 3


def test_versions_newest_first(repo):
    for _ in range(3):
        repo.save(repo.load())
    got = repo.versions(2)
    assert got[0].rev == 3 and len(got) <= 2


# ---------------------------------------------------------------- DynamoDB specifics

def test_every_save_keeps_a_snapshot(settings, dyn, table):
    dyn.post("/api/simulate/failure", json={"node_id": "sub_a"})
    dyn.post("/api/simulate/failure", json={"node_id": "pump_5"})
    versions = dyn.get("/api/audit/versions").json()["versions"]
    assert [v["rev"] for v in versions] == [2, 1]
    assert [v["failures"] for v in versions] == [2, 1]
    assert table("SimulationHistory").scan()["Count"] == 2


def test_stale_writer_gets_a_conflict_not_a_lost_update(settings):
    a, b = dr.DynamoStateRepository(settings), dr.DynamoStateRepository(settings)
    ra, rb = a.load(), b.load()
    ra.failures = [s.Failure(node_id="sub_a", failed_at=0)]
    a.save(ra)
    rb.failures = [s.Failure(node_id="pump_5", failed_at=0)]
    with pytest.raises(WriteConflict, match="changed by someone else"):
        b.save(rb)
    assert rb.rev == 0                                    # the caller's record is left as it was
    assert a.load().failures[0].node_id == "sub_a"        # and the winner's data is intact


def test_conflict_is_a_409_through_the_api(settings, dyn, monkeypatch):
    repo = dyn.app.state.simulation.repo
    real = repo.history.put_item
    def lose(**kw):
        raise ClientError({"Error": {"Code": "ConditionalCheckFailedException", "Message": "x"}}, "PutItem")
    monkeypatch.setattr(repo.history, "put_item", lose)
    r = dyn.post("/api/simulate/failure", json={"node_id": "sub_a"})
    assert r.status_code == 409 and "changed by someone else" in r.json()["detail"]
    monkeypatch.setattr(repo.history, "put_item", real)
    assert dyn.post("/api/simulate/failure", json={"node_id": "sub_a"}).status_code == 201  # a retry succeeds


def test_ttl_is_set_when_configured(settings, table):
    cfg = Settings(**{**settings.__dict__, "history_ttl_days": 30})
    repo = dr.DynamoStateRepository(cfg)
    repo.save(repo.load())
    item = table("SimulationHistory").scan()["Items"][0]
    assert "expires_at" in item


def test_no_ttl_by_default(settings, dyn, table):
    dyn.post("/api/simulate/failure", json={"node_id": "sub_a"})
    assert "expires_at" not in table("SimulationHistory").scan()["Items"][0]


def test_incident_and_dispatch_rows_are_written(settings, dyn, table):
    dyn.post("/api/simulate/failure", json={"node_id": "sub_a", "mode": "none"})
    dyn.post("/api/dispatcher/assign", json={"node_id": "sub_a", "crew_id": "crew_alpha", "at": 10, "mode": "none"})
    dyn.post("/api/dispatcher/recalculate", json={"crew_availability": {"crew_beta": False}, "at": 20})
    inc = table("Incidents").scan()["Items"]
    assert [(i["node_id"], i["status"]) for i in inc] == [("sub_a", "active")]
    assert inc[0]["pk"] == "default#run000001" and inc[0]["sk"] == "0000#sub_a"
    kinds = sorted(a["sk"] for a in table("DispatchAssignments").scan()["Items"])
    assert kinds == ["0010#ASSIGN#crew_alpha#sub_a", "0020#AVAIL#crew_beta#"]


def test_replaced_history_removes_stale_rows(settings, dyn, table):
    dyn.post("/api/simulate/failure", json={"node_id": "sub_a", "at": 60})
    dyn.post("/api/simulate/failure", json={"node_id": "sub_a", "at": 10})   # earlier action replaces the later one
    sks = [i["sk"] for i in table("Incidents").scan()["Items"]]
    assert sks == ["0010#sub_a"]


def test_reset_keeps_earlier_runs_queryable(settings, dyn):
    dyn.post("/api/simulate/failure", json={"node_id": "sub_a", "mode": "none"})
    dyn.post("/api/dispatcher/assign", json={"node_id": "sub_a", "crew_id": "crew_alpha", "at": 5, "mode": "none"})
    dyn.post("/api/simulation/reset", json={})
    dyn.post("/api/simulate/failure", json={"node_id": "sub_a", "mode": "none"})
    by_node = dyn.get("/api/audit/incidents?node_id=sub_a").json()["items"]
    assert [(i["run"], i["status"]) for i in by_node] == [(1, "cleared"), (2, "active")]
    assert by_node[0]["severity"] in {"Low", "Moderate", "High", "Critical"}
    assert dyn.get("/api/audit/assignments?run=1").json()["items"][0]["crew_id"] == "crew_alpha"   # decisions of run 1 kept
    assert dyn.get("/api/audit/assignments").json()["items"] == []                                    # run 2 has none yet
    assert [i["crew_id"] for i in dyn.get("/api/audit/assignments?crew_id=crew_alpha").json()["items"]] == ["crew_alpha"]


def test_projection_failure_does_not_fail_the_request(settings, dyn, monkeypatch):
    def broken(*a, **k):
        raise StorageError("boom")
    monkeypatch.setattr(dr.DynamoStateRepository, "_sync", staticmethod(broken))
    assert dyn.post("/api/simulate/failure", json={"node_id": "sub_a"}).status_code == 201
    assert dyn.get("/api/simulation/state").json()["metrics"]["failed"] == 1   # the state itself was saved


def test_next_save_repairs_a_missed_projection(settings, dyn, table, monkeypatch):
    real = dr.DynamoStateRepository._sync
    monkeypatch.setattr(dr.DynamoStateRepository, "_sync", staticmethod(lambda *a, **k: (_ for _ in ()).throw(StorageError("x"))))
    dyn.post("/api/simulate/failure", json={"node_id": "sub_a"})
    assert table("Incidents").scan()["Count"] == 0
    monkeypatch.setattr(dr.DynamoStateRepository, "_sync", staticmethod(real))
    dyn.post("/api/simulate/failure", json={"node_id": "pump_5"})
    assert table("Incidents").scan()["Count"] == 2


def test_oversized_state_is_refused_cleanly(settings, monkeypatch):
    monkeypatch.setattr(dr, "MAX_ITEM_BYTES", 10)
    repo = dr.DynamoStateRepository(settings)
    r = repo.load()
    with pytest.raises(StorageError, match="too large"):
        repo.save(r)
    assert r.rev == 0


# ---------------------------------------------------------------- database errors become safe 503s

@pytest.mark.parametrize("code,message", [
    ("ResourceNotFoundException", "table was not found"),
    ("AccessDeniedException", "denied access"),
    ("ProvisionedThroughputExceededException", "throttling"),
    ("InternalServerError", "currently unavailable"),
])
def test_database_errors_are_503_with_a_safe_message(settings, dyn, monkeypatch, code, message):
    private_detail = "arn:aws:dynamodb:ap-south-1:123456789012:table/T-SimulationHistory"
    def fail(**kw):
        raise ClientError({"Error": {"Code": code, "Message": private_detail}}, "Query")
    monkeypatch.setattr(dyn.app.state.simulation.repo.history, "query", fail)
    r = dyn.get("/api/simulation/state")
    assert r.status_code == 503 and message in r.json()["detail"]
    assert "123456789012" not in r.text and "arn:" not in r.text


def test_unreachable_dynamodb_is_a_503(settings, dyn, monkeypatch):
    from botocore.exceptions import EndpointConnectionError
    def fail(**kw):
        raise EndpointConnectionError(endpoint_url="https://dynamodb.example")
    monkeypatch.setattr(dyn.app.state.simulation.repo.history, "query", fail)
    r = dyn.get("/api/simulation/revision")
    assert r.status_code == 503 and "could not reach DynamoDB" in r.json()["detail"]


def test_errors_are_logged_with_detail_but_not_returned(settings, dyn, monkeypatch, caplog):
    def fail(**kw):
        raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "user/secret-name is not authorized"}}, "Query")
    monkeypatch.setattr(dyn.app.state.simulation.repo.history, "query", fail)
    with caplog.at_level("ERROR"):
        dyn.get("/api/simulation/state")
    assert any(r.getMessage() == "dynamodb_error" and r.ctx["code"] == "AccessDeniedException" for r in caplog.records)


def test_unexpected_exception_is_a_generic_500(settings, tmp_path, monkeypatch):
    app = create_app(tmp_path / "s.json")
    monkeypatch.setattr(app.state.simulation, "state", lambda *a, **k: 1 / 0)
    r = TestClient(app, raise_server_exceptions=False).get("/api/simulation/state")
    assert r.status_code == 500 and r.json() == {"detail": "Something went wrong on the server."}


# ---------------------------------------------------------------- same behaviour on both backends

STEPS = [
    ("POST", "/api/simulate/failure", {"node_id": "sub_a", "at": 0, "mode": "dispatch"}),
    ("POST", "/api/simulate/failure", {"node_id": "data_center", "at": 30, "mode": "dispatch"}),
    ("POST", "/api/simulate/failure", {"node_id": "sub_a", "at": 0, "mode": "dispatch"}),          # duplicate -> 409
    ("POST", "/api/simulate/failure", {"node_id": "nope"}),                                        # unknown -> 404
    ("POST", "/api/dispatcher/reassign", {"node_id": "sub_a", "crew_id": "crew_delta", "at": 40, "mode": "dispatch"}),
    ("POST", "/api/dispatcher/assign", {"node_id": "sub_a", "crew_id": "crew_gamma", "at": 40, "mode": "dispatch"}),  # no skill -> 422
    ("POST", "/api/dispatcher/recalculate", {"at": 50, "mode": "dispatch", "crew_availability": {"crew_beta": False}}),
    ("POST", "/api/dispatcher/recalculate", {"at": 0, "mode": "dispatch", "weights": {
        "downstream": 0.3, "criticality": 0.2, "urgency": 0.2, "repair_duration": 0.1, "no_alternative": 0.1, "crew_fit": 0.1}}),
    ("POST", "/api/simulate/restore", {"node_id": "data_center", "at": 100, "mode": "dispatch"}),
    ("POST", "/api/simulate/restore", {"node_id": "pump_4", "at": 60, "mode": "dispatch", "backup_minutes": 120}),
    ("POST", "/api/simulation/reset", {"scenario_id": "dual-pump"}),
    ("POST", "/api/simulate/failure", {"node_id": "wtp", "at": 15, "mode": "none"}),
    ("POST", "/api/simulation/reset", {}),
    ("POST", "/api/simulate/failure", {"node_id": "pump_4", "at": 5, "mode": "none"}),
]
READS = ["/api/simulation/state?at=100&mode=dispatch", "/api/simulation/state?at=0&mode=none", "/api/dispatcher/assignments?at=100&mode=dispatch",
         "/api/simulation/forecast", "/api/incidents/history", "/api/incidents?at=50", "/api/simulation/revision", "/api/infrastructure",
         "/api/audit/incidents", "/api/audit/assignments", "/api/audit/incidents?node_id=pump_4"]


def test_identical_api_behaviour_on_both_backends(local, dyn):
    for method, path, body in STEPS:
        a, b = local.request(method, path, json=body), dyn.request(method, path, json=body)
        assert (a.status_code, a.json()) == (b.status_code, b.json()), f"{path} {body}"
        for read in READS:
            a, b = local.get(read), dyn.get(read)
            assert (a.status_code, a.text) == (b.status_code, b.text), f"after {body}: {read}"


def test_ai_context_and_answers_match(local, dyn):
    for c in (local, dyn):
        c.post("/api/simulate/failure", json={"node_id": "sub_a"})
    q = {"question": "What happens if Water Pump 4 fails?"}
    assert local.post("/api/ai/chat", json=q).json() == dyn.post("/api/ai/chat", json=q).json()
    inc = {"node_id": "sub_a"}
    assert local.post("/api/ai/incident", json=inc).json() == dyn.post("/api/ai/incident", json=inc).json()


def test_state_survives_a_restart_in_dynamodb(settings):
    first = TestClient(create_app(settings=settings))
    first.post("/api/simulate/failure", json={"node_id": "sub_a"})
    second = TestClient(create_app(settings=settings))     # a new Lambda container
    assert second.get("/api/simulation/state").json()["metrics"]["failed"] == 1


def test_two_simulations_do_not_share_state(settings):
    other = Settings(**{**settings.__dict__, "simulation_id": "classroom-2"})
    a, b = TestClient(create_app(settings=settings)), TestClient(create_app(settings=other))
    a.post("/api/simulate/failure", json={"node_id": "sub_a"})
    assert b.get("/api/simulation/state").json()["metrics"]["failed"] == 0


# ---------------------------------------------------------------- local mode never needs AWS

def test_local_mode_does_not_touch_boto3_dynamodb(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("local mode must not create a DynamoDB client")
    monkeypatch.setattr(dr, "dynamo_resource", boom)
    c = TestClient(create_app(tmp_path / "s.json"))
    assert c.get("/health").json() == {"status": "ok", "storage": "local"}
    assert c.post("/api/simulate/failure", json={"node_id": "sub_a"}).status_code == 201


# ---------------------------------------------------------------- configuration

def test_settings_defaults_are_local():
    cfg = Settings.from_env({})
    assert cfg.storage == "local" and cfg.history_ttl_days == 0 and cfg.log_format == "text"


def test_settings_in_lambda_log_json():
    assert Settings.from_env({"AWS_LAMBDA_FUNCTION_NAME": "f", "SAMARIUM_CORS_ORIGINS": "https://site.example"}).log_format == "json"


@pytest.mark.parametrize("env,message", [
    ({"SAMARIUM_STORAGE": "mongo"}, "SAMARIUM_STORAGE"),
    ({"SAMARIUM_HISTORY_TTL_DAYS": "soon"}, "whole number"),
    ({"SAMARIUM_HISTORY_TTL_DAYS": "-1"}, "at least 0"),
    ({"SAMARIUM_LOG_FORMAT": "xml"}, "SAMARIUM_LOG_FORMAT"),
])
def test_bad_configuration_is_explained(env, message):
    with pytest.raises(ConfigError, match=message):
        Settings.from_env(env)


def test_settings_read_the_documented_variables():
    cfg = Settings.from_env({"SAMARIUM_STORAGE": "DynamoDB", "SAMARIUM_DDB_TABLE_PREFIX": "g-prod-", "SAMARIUM_TOPOLOGY_ID": "t",
                             "SAMARIUM_SIMULATION_ID": "sim", "SAMARIUM_DDB_ENDPOINT": "http://localhost:8001", "AWS_REGION": "ap-south-1",
                             "SAMARIUM_CORS_ORIGINS": "https://a.example, https://b.example", "SAMARIUM_HISTORY_TTL_DAYS": "90"})
    assert (cfg.storage, cfg.table_prefix, cfg.topology_id, cfg.simulation_id, cfg.ddb_endpoint, cfg.region, cfg.history_ttl_days) == (
        "dynamodb", "g-prod-", "t", "sim", "http://localhost:8001", "ap-south-1", 90)
    assert cfg.cors_origins == ("https://a.example", "https://b.example")


# ---------------------------------------------------------------- seed command

def test_seed_command_end_to_end(aws, monkeypatch, capsys):
    monkeypatch.setenv("SAMARIUM_STORAGE", "dynamodb")
    monkeypatch.setenv("SAMARIUM_DDB_TABLE_PREFIX", "CLI-")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    assert seeder.main(["--create-tables"]) == 0
    assert seeder.main([]) == 0
    out = capsys.readouterr().out
    assert "CLI-InfrastructureNodes: 13 rows" in out and "loaded" in out
    cfg = Settings.from_env()
    assert dr.DynamoTopologyRepository(cfg).load().city.startswith("Port Meridian")


def test_seed_command_reports_missing_tables_plainly(aws, monkeypatch, capsys):
    monkeypatch.setenv("SAMARIUM_DDB_TABLE_PREFIX", "Missing-")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-south-1")
    assert seeder.main([]) == 1
    assert "Error" in capsys.readouterr().err


# ---------------------------------------------------------------- Lambda entry point

def api_event(method, path, body=None, query=""):
    return {"version": "2.0", "routeKey": "$default", "rawPath": path, "rawQueryString": query,
            "headers": {"content-type": "application/json", "host": "abc.execute-api.ap-south-1.amazonaws.com"},
            "requestContext": {"accountId": "1", "apiId": "abc", "domainName": "abc.execute-api.ap-south-1.amazonaws.com",
                               "http": {"method": method, "path": path, "protocol": "HTTP/1.1", "sourceIp": "1.2.3.4", "userAgent": "t"},
                               "requestId": "req-123", "routeKey": "$default", "stage": "$default", "time": "x", "timeEpoch": 0},
            "body": json.dumps(body) if body is not None else None, "isBase64Encoded": False}


@pytest.fixture
def lambda_env(aws, monkeypatch):
    from app import lambda_handler as lh
    monkeypatch.setattr(lh, "_mangum", None)
    for k, v in {"SAMARIUM_STORAGE": "dynamodb", "SAMARIUM_DDB_TABLE_PREFIX": PREFIX, "AWS_DEFAULT_REGION": "ap-south-1",
                 "AWS_LAMBDA_FUNCTION_NAME": "gridsentry-api", "SAMARIUM_CORS_ORIGINS": "https://main.example.amplifyapp.com"}.items():
        monkeypatch.setenv(k, v)
    return lh


def seeded():
    cfg = Settings.from_env()
    resource = dr.dynamo_resource(cfg)
    create_tables(resource, PREFIX)
    seeder.seed(resource, cfg, JsonTopologyRepository().load())


def test_lambda_handler_serves_api_gateway_events(lambda_env):
    seeded()
    ok = lambda_env.handler(api_event("GET", "/health"), None)
    assert ok["statusCode"] == 200 and json.loads(ok["body"]) == {"status": "ok", "storage": "dynamodb"}
    made = lambda_env.handler(api_event("POST", "/api/simulate/failure", {"node_id": "sub_a", "at": 0, "mode": "dispatch"}), None)
    assert made["statusCode"] == 201 and json.loads(made["body"])["failed_node"] == "sub_a"
    state = lambda_env.handler(api_event("GET", "/api/simulation/state", query="at=0&mode=dispatch"), None)
    assert json.loads(state["body"])["metrics"]["failed"] == 1
    dup = lambda_env.handler(api_event("POST", "/api/simulate/failure", {"node_id": "sub_a", "at": 0, "mode": "dispatch"}), None)
    assert dup["statusCode"] == 409


def test_lambda_cors_preflight_and_origin(lambda_env):
    seeded()
    ev = api_event("OPTIONS", "/api/simulate/failure")
    ev["headers"].update({"origin": "https://main.example.amplifyapp.com", "access-control-request-method": "POST", "access-control-request-headers": "content-type"})
    res = lambda_env.handler(ev, None)
    assert res["statusCode"] == 200 and res["headers"]["access-control-allow-origin"] == "https://main.example.amplifyapp.com"
    ev["headers"]["origin"] = "https://evil.example"
    assert "access-control-allow-origin" not in lambda_env.handler(ev, None)["headers"]


def test_lambda_startup_problem_is_a_clear_503_then_recovers(lambda_env):
    res = lambda_env.handler(api_event("GET", "/health"), None)           # tables do not exist yet
    assert res["statusCode"] == 503 and "table was not found" in json.loads(res["body"])["detail"]
    seeded()
    assert lambda_env.handler(api_event("GET", "/health"), None)["statusCode"] == 200   # next invocation retries


def test_lambda_logs_one_json_line_per_request(lambda_env, caplog):
    seeded()
    with caplog.at_level("INFO"):
        lambda_env.handler(api_event("GET", "/api/simulation/revision"), None)
    rec = next(r for r in caplog.records if r.getMessage() == "request")
    assert (rec.ctx["method"], rec.ctx["path"], rec.ctx["status"], rec.ctx["request_id"]) == ("GET", "/api/simulation/revision", 200, "req-123")
    from app.observability import JsonFormatter
    line = json.loads(JsonFormatter().format(rec))
    assert line["msg"] == "request" and line["status"] == 200 and line["level"] == "INFO"
    assert "query" not in line and "body" not in line


# ---------------------------------------------------------------- the schema module describes what gets created

def test_created_tables_match_the_schema(settings):
    client = dr.dynamo_resource(settings).meta.client
    for logical, t in TABLES.items():
        d = client.describe_table(TableName=PREFIX + logical)["Table"]
        assert [(k["AttributeName"], k["KeyType"]) for k in d["KeySchema"]] == [(t.hash[0], "HASH"), (t.range[0], "RANGE")]
        assert sorted(i["IndexName"] for i in d.get("GlobalSecondaryIndexes", [])) == sorted(i.name for i in t.indexes)


def test_visitor_sessions_are_separate_simulations_in_dynamodb(settings, dyn):
    a, b = {"session": "visitor-aaaaaaaa"}, {"session": "visitor-bbbbbbbb"}
    assert dyn.post("/api/simulate/failure", params=a, json={"node_id": "sub_a"}).status_code == 201
    assert dyn.post("/api/simulate/failure", params=b, json={"node_id": "sub_b"}).status_code == 201
    names = lambda p: sorted(n["node_id"] for n in dyn.get("/api/simulation/state", params={"at": 0, "mode": "none", **p}).json()["nodes"] if n["status"] == "FAILED")
    assert names(a) == ["sub_a"] and names(b) == ["sub_b"] and names({}) == []
    assert dyn.post("/api/simulation/reset", params=a, json={}).status_code == 200
    assert names(a) == [] and names(b) == ["sub_b"]
    assert len(dyn.get("/api/audit/incidents", params=b).json()["items"]) == 1      # log rows are scoped too
    # and they are separate partitions, so one visitor's saves cannot conflict with another's
    resource = dr.dynamo_resource(settings)
    sims = {i["simulation_id"] for i in resource.Table(PREFIX + "SimulationHistory").scan()["Items"]}
    assert {"default~visitor-aaaaaaaa", "default~visitor-bbbbbbbb"} <= sims


def test_lambda_keeps_visitors_apart_through_api_gateway_events(lambda_env):
    """The session id travels in the query string of the API Gateway event, and each one is its own DynamoDB simulation."""
    seeded()
    a, b = "session=visitor-aaaaaaaa", "session=visitor-bbbbbbbb"
    made = lambda_env.handler(api_event("POST", "/api/simulate/failure", {"node_id": "sub_a", "at": 0, "mode": "dispatch"}, query=a), None)
    assert made["statusCode"] == 201
    failed = lambda q: json.loads(lambda_env.handler(api_event("GET", "/api/simulation/state", query=f"at=0&mode=none&{q}" if q else "at=0&mode=none"), None)["body"])["metrics"]["failed"]
    assert failed(a) == 1 and failed(b) == 0 and failed("") == 0
    bad = lambda_env.handler(api_event("GET", "/api/simulation/state", query="at=0&session=x"), None)
    assert bad["statusCode"] == 422
