"""
Rehearsal of the AWS deployment on this machine. It is NOT AWS and proves nothing about AWS itself. It does run the real thing
that Lambda would run, over the real protocols:

  verify_deployment.py --HTTP--> shim --(API Gateway HTTP API v2 event)--> app.lambda_handler.handler (Mangum + FastAPI)
                                                    --boto3 DynamoDB protocol over HTTP--> moto server (DynamoDB stand-in)
                                                    --boto3 Bedrock Converse over HTTP-->  mock Converse server

The settings are the production ones from template.yaml (SAMARIUM_ENV=production, DynamoDB, JSON logs, CORS origin, Bedrock model).
Run:  python qa/lambda_rehearsal.py      (needs backend/requirements-dev.txt)
"""
import asyncio, base64, json, logging, os, re, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
SITE, REGION, PREFIX = "https://main.d1abc.amplifyapp.com", "ap-south-1", "gridsentry-prod-"
DDB, BEDROCK, SHIM = 5556, 9198, 8701

# Production settings, exactly the names template.yaml sets. The AWS credentials are dummy values for the local DynamoDB stand-in only.
os.environ.update({
    "AWS_LAMBDA_FUNCTION_NAME": "gridsentry-prod-api", "SAMARIUM_ENV": "production", "SAMARIUM_STORAGE": "dynamodb",
    "SAMARIUM_DDB_TABLE_PREFIX": PREFIX, "SAMARIUM_CORS_ORIGINS": SITE, "SAMARIUM_ENABLE_DOCS": "true", "SAMARIUM_LOG_FORMAT": "json",
    "SAMARIUM_HISTORY_TTL_DAYS": "90", "BEDROCK_MODEL_ID": "global.amazon.nova-2-lite-v1:0", "BEDROCK_READ_TIMEOUT_S": "15", "BEDROCK_MAX_ATTEMPTS": "1",
    "AWS_REGION": REGION, "AWS_DEFAULT_REGION": REGION, "AWS_ACCESS_KEY_ID": "local-standin", "AWS_SECRET_ACCESS_KEY": "local-standin",
    "SAMARIUM_DDB_ENDPOINT": f"http://127.0.0.1:{DDB}", "AWS_ENDPOINT_URL_BEDROCK_RUNTIME": f"http://127.0.0.1:{BEDROCK}", "NO_PROXY": "127.0.0.1,localhost",
})
for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "AWS_CA_BUNDLE"):
    os.environ.pop(k, None)

# ------------------------------------------------------------------ DynamoDB stand-in with the real tables and the real seed
from moto.server import ThreadedMotoServer
moto_server = ThreadedMotoServer(port=DDB, verbose=False); moto_server.start()
from app.data.dynamo import repositories as dr
from app.data.dynamo.schema import create_tables
from app.data.repository import JsonTopologyRepository
from app.deploy import seed as seeder
from app.settings import Settings
cfg = Settings.from_env()
resource = dr.dynamo_resource(cfg)
create_tables(resource, PREFIX)
seeder.seed(resource, cfg, JsonTopologyRepository().load())

# ------------------------------------------------------------------ Bedrock Converse stand-in
MODE = {"name": "honest"}
class Converse(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])) or b"{}")
        prompt = body["messages"][0]["content"][0]["text"]
        data = json.loads(re.search(r"<data>\n(.*?)\n</data>", prompt, re.S).group(1))
        def send(code, payload, kind=None):
            raw = json.dumps(payload).encode(); self.send_response(code); self.send_header("content-type", "application/json")
            if kind: self.send_header("x-amzn-errortype", kind)
            self.end_headers(); self.wfile.write(raw)
        if MODE["name"] == "denied":
            return send(403, {"message": "User: arn:aws:sts::123456789012:assumed-role/x is not authorized to perform: bedrock:InvokeModel"}, "AccessDeniedException")
        f = data["failed_node"]; nxt = sorted((n for n in data["affected_infrastructure"] if n["status"] == "AT_RISK"), key=lambda n: n["predicted_failure"])
        text = json.dumps({"what_failed": f"{f['name']} failed.", "why": "Simulated failure.", "affected": ", ".join(n["name"] for n in data["affected_infrastructure"]) + ".",
                           "next": f"{nxt[0]['name']} at {nxt[0]['predicted_failure']}." if nxt else "Nothing.", "time_available": f"{nxt[0]['time_until_failure']} remain." if nxt else "n/a",
                           "most_critical": "See the repair ranking.", "actions": ["Follow the repair ranking."]})
        send(200, {"output": {"message": {"role": "assistant", "content": [{"text": text}]}}, "stopReason": "end_turn", "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2}, "metrics": {"latencyMs": 1}})
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", BEDROCK), Converse).serve_forever, daemon=True).start()

# ------------------------------------------------------------------ API Gateway HTTP API (payload v2) in front of the Lambda handler
from app import lambda_handler
records: list[logging.LogRecord] = []
class Keep(logging.Handler):
    def emit(self, r): records.append(r)
logging.getLogger().addHandler(Keep())
invocations = []
CONTAINER = threading.Lock()   # a Lambda container handles one invocation at a time
logging.getLogger("werkzeug").setLevel(logging.ERROR)

class Gateway(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def handle_any(self):
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b""
        u = urlsplit(self.path)
        try: body, b64 = raw.decode(), False
        except UnicodeDecodeError: body, b64 = base64.b64encode(raw).decode(), True
        headers = {k.lower(): v for k, v in self.headers.items()}
        event = {"version": "2.0", "routeKey": "ANY /{proxy+}", "rawPath": u.path, "rawQueryString": u.query, "headers": headers,
                 "queryStringParameters": dict(p.split("=", 1) for p in u.query.split("&") if "=" in p) or None,
                 "requestContext": {"accountId": "123456789012", "apiId": "rehearsal", "domainName": "rehearsal.execute-api.ap-south-1.amazonaws.com",
                                    "http": {"method": self.command, "path": u.path, "protocol": "HTTP/1.1", "sourceIp": "203.0.113.7", "userAgent": headers.get("user-agent", "")},
                                    "requestId": f"req-{len(invocations)}", "routeKey": "ANY /{proxy+}", "stage": "$default", "time": "now", "timeEpoch": int(time.time() * 1000)},
                 "body": body or None, "isBase64Encoded": b64}
        started = time.perf_counter()
        with CONTAINER:
            asyncio.set_event_loop(asyncio.new_event_loop())   # Lambda's runtime thread has a loop; this worker thread needs one
            res = lambda_handler.handler(event, None)
        invocations.append((self.command, u.path, res["statusCode"], time.perf_counter() - started))
        out = res.get("body") or ""
        payload = base64.b64decode(out) if res.get("isBase64Encoded") else out.encode()
        self.send_response(res["statusCode"])
        for k, v in (res.get("headers") or {}).items():
            if k.lower() not in ("content-length", "transfer-encoding", "connection"): self.send_header(k, v)
        self.send_header("content-length", str(len(payload))); self.end_headers(); self.wfile.write(payload)
    do_GET = do_POST = do_OPTIONS = do_PUT = do_DELETE = handle_any

threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", SHIM), Gateway).serve_forever, daemon=True).start()

# ------------------------------------------------------------------ run the live verifier against it
def verify(*extra):
    p = subprocess.run([sys.executable, str(ROOT / "scripts" / "verify_deployment.py"), f"http://127.0.0.1:{SHIM}", *extra], capture_output=True, text=True, env={"PATH": os.environ["PATH"]})
    print(p.stdout.rstrip()); return p.returncode

print("=" * 78 + "\nRUN 1: Bedrock answering (mock Converse), docs on, CORS for the website\n" + "=" * 78)
rc1 = verify("--origin", SITE, "--expect-docs", "yes", "--require-bedrock")
print("\n" + "=" * 78 + "\nRUN 2: Bedrock denying access (403). The API must stay up and fall back\n" + "=" * 78)
MODE["name"] = "denied"
rc2 = verify("--origin", SITE, "--expect-docs", "yes")
print("\n" + "=" * 78 + "\nRUN 3: the same denial must FAIL when Bedrock is required\n" + "=" * 78)
rc3 = verify("--require-bedrock")

print("\n" + "=" * 78 + "\nWHAT THE LAMBDA HANDLER AND DYNAMODB SAW\n" + "=" * 78)
ok = True
def note(good, text):
    global ok; ok &= bool(good); print(("  ok   " if good else "FAIL   ") + text)
note(rc1 == 0, f"run 1 exit code {rc1} (expected 0)")
note(rc2 == 0, f"run 2 exit code {rc2} (expected 0: Bedrock denied, API still correct, fallback used)")
note(rc3 == 1, f"run 3 exit code {rc3} (expected 1: --require-bedrock must fail while Bedrock is denied)")
note(len(invocations) > 60 and all(s < 500 for _, _, s, _ in invocations), f"{len(invocations)} Lambda invocations, none returned a 5xx")
cold = invocations[0]
note(True, f"first invocation (cold start: build app, read topology from DynamoDB) took {cold[3]:.2f}s; later ones median {sorted(i[3] for i in invocations[1:])[len(invocations)//2]:.3f}s")
table = lambda name: resource.Table(PREFIX + name)
sims = {i["simulation_id"] for i in table("SimulationHistory").scan()["Items"]}
note(len(sims) == 3 and all(s.startswith("default~verify-") for s in sims), f"each verifier run used its own DynamoDB partition: {len(sims)} simulations, none is the shared 'default'")
node_rows = [i for i in table("InfrastructureNodes").scan()["Items"] if not i["node_id"].startswith("#")]  # the table also holds one META row (#META: city + scenarios)
note(len(node_rows) == 12 and table("RepairCrews").scan()["Count"] == 4 and table("InfrastructureDependencies").scan()["Count"] == 14, "topology rows present (12 nodes, 14 dependencies, 4 crews)")
note(all("expires_at" in i for i in table("SimulationHistory").scan()["Items"]), "snapshots carry a 90-day expiry (TTL attribute)")
errors = [r for r in records if r.levelno >= logging.ERROR]
note(not errors, f"no ERROR log records ({len(records)} records in total)")
logged = " ".join(r.getMessage() + json.dumps(getattr(r, "ctx", ""), default=str) for r in records)
note("local-standin" not in logged and "AWS_SECRET" not in logged, "no credentials in the logs")
moto_server.stop()
print("\nREHEARSAL " + ("PASSED" if ok else "FAILED") + "  (local stand-ins, not AWS)")
sys.exit(0 if ok else 1)
