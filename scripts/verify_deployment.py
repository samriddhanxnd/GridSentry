#!/usr/bin/env python3
"""
Checks a LIVE GridSentry API end to end and prints PASS/FAIL for every step. Standard library only.

    python scripts/verify_deployment.py https://<api-id>.execute-api.<region>.amazonaws.com --origin https://<your-site>
    GRIDSENTRY_API_URL=https://... python scripts/verify_deployment.py

It runs inside its own throw-away session id (`verify-xxxxxxxx`), so it never touches the shared simulation or a real
visitor's. Everything it creates is reset at the end. Exit code 0 only if every required check passed.
Options: --origin ORIGIN (also test CORS), --require-bedrock (fail if the AI answer is the built-in fallback),
         --expect-docs yes|no|any, --timeout SECONDS.
"""
import argparse
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

results: list[tuple[str, str, str]] = []     # (status, name, detail)


def record(status: str, name: str, detail: str = "") -> bool:
    results.append((status, name, detail))
    print(f"  {status:<4} {name}" + (f"  [{detail}]" if detail else ""), flush=True)
    return status != "FAIL"


def check(ok: bool, name: str, detail: str = "") -> bool:
    return record("PASS" if ok else "FAIL", name, detail)


class Api:
    def __init__(self, base: str, timeout: float):
        self.base, self.timeout = base.rstrip("/"), timeout
        self.session = "verify-" + secrets.token_hex(6)

    def call(self, method: str, path: str, body=None, *, session=True, headers=None, raw=None):
        query = ("&" if "?" in path else "?") + "session=" + self.session if session else ""
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path + query, data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
        started = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:  # nosec B310
                status, hdrs, payload = r.status, dict(r.headers.items()), r.read()
        except urllib.error.HTTPError as e:
            status, hdrs, payload = e.code, dict(e.headers.items()), e.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            return 0, {}, f"{type(e).__name__}: {getattr(e, 'reason', e)}", time.perf_counter() - started
        elapsed = time.perf_counter() - started
        try:
            parsed = json.loads(payload)
        except ValueError:
            parsed = payload.decode(errors="replace")
        return status, {k.lower(): v for k, v in hdrs.items()}, parsed, elapsed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("url", nargs="?", default=os.environ.get("GRIDSENTRY_API_URL"))
    ap.add_argument("--origin", default=os.environ.get("GRIDSENTRY_ORIGIN"))
    ap.add_argument("--require-bedrock", action="store_true")
    ap.add_argument("--expect-docs", choices=["yes", "no", "any"], default="any")
    ap.add_argument("--timeout", type=float, default=30)
    a = ap.parse_args()
    if not a.url:
        ap.error("give the API URL as an argument or in GRIDSENTRY_API_URL")
    if not re.match(r"^https?://", a.url):
        ap.error("the API URL must start with https:// (or http:// for a local test)")
    api = Api(a.url, a.timeout)
    print(f"Verifying {api.base}  (session {api.session})\n")

    # ---- health
    s, h, j, t = api.call("GET", "/health", session=False)
    if s == 0:
        print(f"\nCannot reach the API: {j}")
        return 2
    check(s == 200 and isinstance(j, dict) and j.get("status") == "ok", "GET /health", f"{s}, {t:.2f}s (first request, includes any cold start)")
    check(isinstance(j, dict) and j.get("storage") == "dynamodb", "health reports DynamoDB storage", str(j.get("storage") if isinstance(j, dict) else j)) \
        if "amazonaws.com" in api.base else record("SKIP", "health reports DynamoDB storage", "not an AWS URL")
    check(h.get("x-content-type-options") == "nosniff" and h.get("cache-control") == "no-store", "security headers present")

    # ---- CORS
    if a.origin:
        s, h, _, _ = api.call("GET", "/health", session=False, headers={"Origin": a.origin})
        check(h.get("access-control-allow-origin") == a.origin, "CORS allows the website origin", a.origin)
        s, h, _, _ = api.call("OPTIONS", "/api/simulate/failure", session=False,
                              headers={"Origin": a.origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"})
        check(s in (200, 204) and h.get("access-control-allow-origin") == a.origin, "CORS preflight for POST succeeds", str(s))
        s, h, _, _ = api.call("GET", "/health", session=False, headers={"Origin": "https://evil.example"})
        check("access-control-allow-origin" not in h, "another origin gets no CORS permission")
    else:
        record("SKIP", "CORS checks", "pass --origin https://your-site to test them")

    # ---- 1. infrastructure retrieval
    s, _, inf, t = api.call("GET", "/api/infrastructure")
    ok = s == 200 and isinstance(inf, dict) and inf.get("nodes") and inf.get("edges") and inf.get("crews")
    check(bool(ok), "GET /api/infrastructure", f"{s}, {t:.2f}s" + (f", {len(inf['nodes'])} nodes, {len(inf['edges'])} edges, {len(inf['crews'])} crews" if ok else ""))
    if not ok or "sub_a" not in {n["id"] for n in inf["nodes"]}:
        print("\nThe topology is missing. Run the seed command (docs/DEPLOYMENT.md step 2). Stopping.")
        return 1
    node_count = len(inf["nodes"])

    # ---- 2. failure simulation
    s, _, f, t = api.call("POST", "/api/simulate/failure", {"node_id": "sub_a", "at": 0, "mode": "dispatch"})
    check(s == 201 and f.get("failed_node") == "sub_a" and f.get("total_affected", 0) > 0, "POST /api/simulate/failure (Substation A)",
          f"{s}, {t:.2f}s" + (f", {f['total_affected']} affected, severity {f.get('severity')}" if s == 201 else f", {f}"))
    s, _, st, _ = api.call("GET", "/api/simulation/state?at=0&mode=dispatch")
    check(s == 200 and st["metrics"]["failed"] == 1 and any(n["node_id"] == "sub_a" and n["status"] == "FAILED" for n in st["nodes"]), "state shows Substation A failed")
    s, _, dup, _ = api.call("POST", "/api/simulate/failure", {"node_id": "sub_a", "at": 0, "mode": "dispatch"})
    check(s == 409, "failing it twice is refused", str(s))

    # ---- 3. incident history
    s, _, hist, t = api.call("GET", "/api/incidents/history")
    check(s == 200 and any(e["node_id"] == "sub_a" and e["status"] == "active" for e in hist.get("entries", [])), "GET /api/incidents/history lists the incident", f"{s}, {t:.2f}s")

    # ---- 4. crew dispatch recalculation
    s, _, d, t = api.call("POST", "/api/dispatcher/recalculate", {"at": 0, "mode": "dispatch", "crew_availability": {"crew_alpha": False}})
    target = next((x for x in d.get("targets", []) if x["node_id"] == "sub_a"), None) if s == 200 else None
    other = bool(target) and ((target["crew"] and target["crew"]["crew_id"] != "crew_alpha") or (not target["crew"] and target["unassigned_reason"]))
    check(other, "POST /api/dispatcher/recalculate (Alpha off duty): another crew or a flagged emergency", f"{s}, {t:.2f}s, " + (target["crew"]["name"] if target and target["crew"] else "unassigned"))
    s, _, d, _ = api.call("POST", "/api/dispatcher/recalculate", {"at": 0, "mode": "dispatch", "crew_availability": {"crew_alpha": True}})
    target = next((x for x in d.get("targets", []) if x["node_id"] == "sub_a"), None) if s == 200 else None
    check(bool(target and target["crew"] and target["crew"]["crew_id"] == "crew_alpha"), "Alpha back on duty: the specialist is chosen again")

    # ---- 5. crew assignment
    s, _, view, _ = api.call("GET", "/api/dispatcher/assignments?at=0&mode=none")
    tgt = next((x for x in view.get("targets", []) if x["node_id"] == "sub_a"), None) if s == 200 else None
    pick = next((o for o in (tgt or {}).get("crew_options", []) if o["eligible"] and o["crew_id"] != "crew_alpha"), None)
    if pick:
        s, _, asg, t = api.call("POST", "/api/dispatcher/assign", {"node_id": "sub_a", "crew_id": pick["crew_id"], "at": 0, "mode": "none"})
        mine = next((x for x in asg.get("targets", []) if x["node_id"] == "sub_a"), None) if s == 201 else None
        check(bool(mine and mine["crew"] and mine["crew"]["crew_id"] == pick["crew_id"] and mine["crew"]["manual"]), "POST /api/dispatcher/assign (manual)", f"{s}, {t:.2f}s, {pick['name']}")
    else:
        check(False, "POST /api/dispatcher/assign (manual)", "no eligible crew option to assign")
    s, _, bad, _ = api.call("POST", "/api/dispatcher/assign", {"node_id": "sub_a", "crew_id": "crew_beta", "at": 0, "mode": "none"})
    check(s in (409, 422) and isinstance(bad, dict) and "detail" in bad, "assigning an unqualified crew is refused with a reason", str(s))

    # ---- 6. AI incident explanation
    s, _, ai, t = api.call("POST", "/api/ai/incident", {"node_id": "sub_a", "at": 0, "mode": "dispatch"})
    ex = ai.get("explanation", {}) if s == 200 else {}
    text = json.dumps(ex)
    check(s == 200 and all(ex.get(k) for k in ("what_failed", "why", "affected", "next", "actions")) and "Substation A" in text, "POST /api/ai/incident returns a complete explanation naming the failed node", f"{s}, {t:.2f}s")
    if s == 200 and ai.get("source") == "bedrock":
        record("PASS", "AI explanation was written by Amazon Bedrock")
    elif s == 200:
        (check(False, "AI explanation was written by Amazon Bedrock", f"fallback used: {ai.get('notice')}") if a.require_bedrock
         else record("WARN", "AI used the built-in fallback, not Bedrock (the app still works)", str(ai.get("notice"))))
    s, _, status, _ = api.call("GET", "/api/ai/status")
    check(s == 200 and "configured" in status, "GET /api/ai/status", f"configured={status.get('configured')}, model={status.get('model')}" if s == 200 else str(s))

    # ---- 7. restoration
    s, _, r, t = api.call("POST", "/api/simulate/restore", {"node_id": "sub_a", "at": 150, "mode": "none"})
    check(s == 200 and r.get("action") == "node_restored" and r["state"]["metrics"]["failed"] == 0, "POST /api/simulate/restore", f"{s}, {t:.2f}s")
    s, _, again, _ = api.call("POST", "/api/simulate/restore", {"node_id": "sub_a", "at": 150, "mode": "none"})
    check(s in (409, 422), "restoring a healthy node is refused", str(s))

    # ---- 8. reset
    api.call("POST", "/api/simulate/failure", {"node_id": "sub_b", "at": 0, "mode": "none"})
    s, _, z, t = api.call("POST", "/api/simulation/reset", {})
    check(s == 200 and z["metrics"]["failed"] == 0 and z["metrics"]["operational"] == node_count, "POST /api/simulation/reset", f"{s}, {t:.2f}s")
    s, _, hist2, _ = api.call("GET", "/api/incidents/history")
    check(s == 200 and any(e["node_id"] == "sub_a" for e in hist2.get("entries", [])), "incident history survives a reset")

    # ---- error handling and limits
    s, _, e1, _ = api.call("POST", "/api/simulate/failure", {"node_id": "does_not_exist"})
    check(s == 404 and "detail" in e1, "unknown node gives a clear 404", str(s))
    s, _, e2, _ = api.call("POST", "/api/simulate/failure", {"node_id": 5})
    check(s == 422, "invalid input gives 422", str(s))
    s, _, e3, _ = api.call("POST", "/api/ai/chat", raw=b'{"question":"' + b"x" * 100_000 + b'"}')
    check(s == 413, "an oversized request is refused with 413", str(s))
    s, _, e4, _ = api.call("GET", "/api/simulation/state?session=bad", session=False)
    check(s == 422, "a malformed session id is refused", str(s))
    leak = re.compile(r"Traceback|arn:aws|\.py\b|File \"|dynamodb\.[a-z0-9-]+\.amazonaws")
    check(not any(leak.search(json.dumps(x)) for x in (e1, e2, e3, e4, bad)), "error messages reveal no stack traces, ARNs or file paths")

    # ---- docs
    s, _, _, _ = api.call("GET", "/docs", session=False)
    if a.expect_docs == "any":
        record("INFO", "API documentation page", f"/docs -> {s} ({'public' if s == 200 else 'disabled'})")
    else:
        check((s == 200) == (a.expect_docs == "yes"), f"API documentation is {'public' if a.expect_docs == 'yes' else 'disabled'} as expected", f"/docs -> {s}")

    api.call("POST", "/api/simulation/reset", {})      # leave the throw-away session clean
    failed = [r for r in results if r[0] == "FAIL"]
    print(f"\n{sum(r[0] == 'PASS' for r in results)} passed, {len(failed)} failed, {sum(r[0] == 'WARN' for r in results)} warnings, {sum(r[0] == 'SKIP' for r in results)} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
