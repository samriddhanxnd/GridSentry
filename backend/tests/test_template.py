"""Checks on template.yaml: it matches the Python schema, and the Lambda role stays least-privilege."""
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from app.data.dynamo.schema import TABLES

TEMPLATE = Path(__file__).resolve().parents[2] / "template.yaml"


class Loader(yaml.SafeLoader):
    pass


def intrinsic(loader, suffix, node):
    value = (loader.construct_scalar(node) if isinstance(node, yaml.ScalarNode) else
             loader.construct_sequence(node, deep=True) if isinstance(node, yaml.SequenceNode) else
             loader.construct_mapping(node, deep=True))
    return {suffix if suffix in ("Ref", "Condition") else f"Fn::{suffix}": value}


Loader.add_multi_constructor("!", intrinsic)


@pytest.fixture(scope="module")
def template():
    return yaml.load(TEMPLATE.read_text(), Loader=Loader)


def resources(template, kind):
    return {k: v["Properties"] for k, v in template["Resources"].items() if v["Type"] == kind}


def logical_name(props):
    return props["TableName"]["Fn::Sub"].rsplit("-", 1)[1]


def test_tables_match_the_python_schema(template):
    found = {logical_name(p): p for p in resources(template, "AWS::DynamoDB::Table").values()}
    assert set(found) == set(TABLES)
    for name, expected in TABLES.items():
        p = found[name]
        assert p["BillingMode"] == "PAY_PER_REQUEST"
        assert [(k["AttributeName"], k["KeyType"]) for k in p["KeySchema"]] == [(expected.hash[0], "HASH"), (expected.range[0], "RANGE")]
        defined = {a["AttributeName"]: a["AttributeType"] for a in p["AttributeDefinitions"]}
        needed = {expected.hash, expected.range} | {a for i in expected.indexes for a in (i.hash, i.range)}
        assert defined == dict(needed), name
        gsis = {g["IndexName"]: [(k["AttributeName"], k["KeyType"]) for k in g["KeySchema"]] for g in p.get("GlobalSecondaryIndexes", [])}
        assert gsis == {i.name: [(i.hash[0], "HASH"), (i.range[0], "RANGE")] for i in expected.indexes}, name
        ttl = p.get("TimeToLiveSpecification", {}).get("AttributeName")
        assert ttl == expected.ttl, name


def test_every_state_table_has_point_in_time_recovery(template):
    for p in resources(template, "AWS::DynamoDB::Table").values():
        if logical_name(p) in {"SimulationHistory", "Incidents", "DispatchAssignments"}:
            assert p["PointInTimeRecoverySpecification"]["PointInTimeRecoveryEnabled"] is True


def statements(template):
    role = resources(template, "AWS::IAM::Role")["ApiRole"]
    out = []
    for st in role["Policies"][0]["PolicyDocument"]["Statement"]:
        out.append(st["Fn::If"][1] if "Fn::If" in st else st)
    return out


def as_list(x):
    return x if isinstance(x, list) else [x]


def test_role_has_no_wildcards(template):
    for st in statements(template):
        for action in as_list(st["Action"]):
            assert "*" not in action, st["Sid"]
        for res in as_list(st["Resource"]):
            assert res != "*", st["Sid"]


def test_role_allows_only_the_dynamodb_actions_the_code_uses(template):
    allowed = {"dynamodb:Query", "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:DeleteItem", "dynamodb:BatchWriteItem"}
    actions = {a for st in statements(template) for a in as_list(st["Action"]) if a.startswith("dynamodb:")}
    assert actions <= allowed
    for forbidden in ("dynamodb:Scan", "dynamodb:DeleteTable", "dynamodb:CreateTable", "dynamodb:UpdateTable"):
        assert forbidden not in actions


def test_topology_tables_are_read_only_for_the_api(template):
    topo = next(s for s in statements(template) if s["Sid"] == "ReadTopology")
    assert set(topo["Action"]) == {"dynamodb:Query", "dynamodb:GetItem"}
    others = [r for s in statements(template) if s["Sid"] != "ReadTopology" for r in as_list(s["Resource"])]
    text = str(others)
    for table in ("NodesTable", "DependenciesTable", "CrewsTable"):
        assert table not in text, f"{table} is writable by the API role"


def test_snapshots_are_append_only(template):
    st = next(s for s in statements(template) if s["Sid"] == "ReadAndAppendSimulationSnapshots")
    assert set(st["Action"]) == {"dynamodb:Query", "dynamodb:PutItem"}   # no delete: history cannot be erased through the API


def test_bedrock_is_invoke_only(template):
    bedrock = [s for s in statements(template) if "bedrock:InvokeModel" in as_list(s["Action"])]
    assert len(bedrock) == 4  # global profile (3) + direct model (1); only one set is active per deployment
    assert {a for s in bedrock for a in as_list(s["Action"])} == {"bedrock:InvokeModel"}


def test_logs_are_limited_to_the_functions_own_log_group(template):
    st = next(s for s in statements(template) if s["Sid"] == "WriteOwnLogs")
    assert set(st["Action"]) == {"logs:CreateLogStream", "logs:PutLogEvents"}
    assert st["Resource"] == {"Fn::GetAtt": "ApiLogGroup.Arn"}


def test_function_configuration(template):
    f = resources(template, "AWS::Serverless::Function")["ApiFunction"]
    assert f["Handler"] == "app.lambda_handler.handler" and f["Timeout"] < 30   # API Gateway gives up at 30 s
    env = f["Environment"]["Variables"]
    assert env["SAMARIUM_STORAGE"] == "dynamodb" and env["SAMARIUM_LOG_FORMAT"] == "json"
    assert int(env["BEDROCK_READ_TIMEOUT_S"]) + 4 < f["Timeout"]                # connect + read fits inside the Lambda timeout
    assert not any(k.startswith("AWS_") for k in env), "AWS_* variables are reserved or secrets; never set them here"
    assert "Role" in f                                                          # our role, not a generated broad one


def test_no_credentials_in_the_template():
    text = TEMPLATE.read_text()
    for needle in ("AKIA", "aws_secret", "SecretAccessKey", "password"):
        assert needle.lower() not in text.lower()


def test_template_passes_cfn_lint():
    exe = Path(sys.executable).parent / "cfn-lint"
    if not exe.exists():
        pytest.skip("cfn-lint is not installed (pip install -r requirements-dev.txt)")
    result = subprocess.run([str(exe), str(TEMPLATE)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_no_secrets_committed():
    root = TEMPLATE.parent
    risky = []
    for path in root.rglob("*"):
        if path.is_file() and not any(p in path.parts for p in ("node_modules", ".git", "dist", "__pycache__", ".pytest_cache", ".aws-sam", ".venv", "venv", "site-packages")):
            if path.name in {".env", "samconfig.toml", "credentials"} or path.suffix == ".pem":
                risky.append(str(path))
            elif path.suffix in {".py", ".ts", ".tsx", ".yaml", ".yml", ".toml", ".md", ".json", ".example"} and "AKIA" in path.read_text(errors="ignore") \
                    and path.name not in {"test_template.py", "test_ai.py"}:
                risky.append(str(path))
    assert not risky, risky


def test_ai_routes_have_their_own_lower_throttle(template):
    """Bedrock costs money, so /api/ai/* must be throttled separately and harder than the rest of the API."""
    api = template["Resources"]["HttpApi"]["Properties"]
    events = template["Resources"]["ApiFunction"]["Properties"]["Events"]
    keys = {f"{e['Properties']['Method']} {e['Properties']['Path']}" for e in events.values()}
    ((key, limits),) = api["RouteSettings"].items()
    assert key in keys, "RouteSettings must name a route the function actually has, or API Gateway ignores it"
    assert key.startswith("ANY /api/ai/")
    default = api["DefaultRouteSettings"]
    assert limits["ThrottlingRateLimit"] < default["ThrottlingRateLimit"] and limits["ThrottlingBurstLimit"] < default["ThrottlingBurstLimit"]


def test_cors_origin_is_required_and_validated(template):
    import re
    param = template["Parameters"]["CorsOrigins"]
    assert "Default" not in param, "a default origin would let a deploy succeed with a site that cannot reach the API"
    pattern = re.compile(param["AllowedPattern"])
    for good in ("https://main.d1abc.amplifyapp.com", "http://localhost:5173", "https://a.example,https://b.example:8443"):
        assert pattern.match(good), good
    for bad in ("*", "https://a.example/", "https://a.example/app", "a.example", "https://a.example, https://b.example", ""):
        assert not pattern.match(bad), bad


def test_function_runs_in_production_mode(template):
    env = template["Resources"]["ApiFunction"]["Properties"]["Environment"]["Variables"]
    assert env["SAMARIUM_ENV"] == "production" and env["SAMARIUM_CORS_ORIGINS"] == {"Ref": "CorsOrigins"}


def test_docs_switch_and_public_urls(template):
    env = template["Resources"]["ApiFunction"]["Properties"]["Environment"]["Variables"]
    assert template["Parameters"]["EnableDocs"]["Default"] == "false" and env["SAMARIUM_ENABLE_DOCS"] == {"Ref": "EnableDocs"}
    assert {"ApiUrl", "HealthUrl", "DocsUrl"} <= set(template["Outputs"])
