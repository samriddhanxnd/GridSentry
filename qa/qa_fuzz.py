"""Randomised sequences of operator actions against the live API, checked against the oracle and against invariants."""
import os, random, subprocess, sys, tempfile, time
import httpx
import oracle as O

PORT = 8101
env = {"PATH": os.environ["PATH"], "SAMARIUM_STATE_PATH": tempfile.mktemp(suffix=".json")}
srv = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "app.main:app", "--port", str(PORT)], cwd=str(O.Path(__file__).parent.parent / "backend"), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
c = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=30)
for _ in range(60):
    try:
        if c.get("/health").status_code == 200: break
    except Exception: time.sleep(0.25)
problems, seqs = [], int(sys.argv[1]) if len(sys.argv) > 1 else 40
NODE_IDS = list(O.NODES)
by = lambda s: {n["node_id"]: n for n in s["nodes"]}
def st(at, mode): return c.get("/api/simulation/state", params={"at": at, "mode": mode}).json()
def asg(at, mode): return c.get("/api/dispatcher/assignments", params={"at": at, "mode": mode}).json()
def note(seed, msg): problems.append(f"seed {seed}: {msg}")

for seed in range(seqs):
    rnd = random.Random(seed); c.post("/api/simulation/reset", json={})
    spans, resup, log = {}, [], []          # operator-visible model for mode "none"
    for _ in range(rnd.randint(2, 10)):
        kind = rnd.choice(["fail", "fail", "fail", "restore", "resupply"]); at = rnd.choice([0, 0, 5, 20, 45, 60, 100, 150, 300])
        if kind == "fail":
            n = rnd.choice(NODE_IDS); r = c.post("/api/simulate/failure", json={"node_id": n, "at": at, "mode": "none"})
            log.append((kind, n, at, r.status_code))
            if r.status_code == 201:   # documented: acting earlier on the timeline replaces this node's later history
                spans[n] = [(f, (at if e is None else min(e, at))) for f, e in spans.get(n, []) if f < at] + [(at, None)]
            elif r.status_code not in (409, 422): note(seed, f"fail {n}@{at} → {r.status_code} {r.text[:100]}")
        elif kind == "restore" and spans:
            n = rnd.choice(list(spans)); r = c.post("/api/simulate/restore", json={"node_id": n, "at": at, "mode": "none"}); log.append((kind, n, at, r.status_code))
            if r.status_code == 200 and r.json()["action"] == "node_restored":
                spans[n] = [(f, at if (f <= at and (e is None or e > at)) else e) for f, e in spans[n]]
            elif r.status_code not in (404, 409, 422): note(seed, f"restore {n}@{at} → {r.status_code} {r.text[:100]}")
        elif kind == "resupply":
            n = rnd.choice(NODE_IDS); m = rnd.choice([30, 60, 120]); r = c.post("/api/simulate/restore", json={"node_id": n, "at": at, "mode": "none", "backup_minutes": m}); log.append((kind, n, at, m, r.status_code))
            if r.status_code == 200: resup.append({"node_id": n, "at": at, "minutes": m})
            elif r.status_code not in (404, 409, 422): note(seed, f"resupply {n}@{at} → {r.status_code} {r.text[:100]}")
    # compare against oracle at several times (mode none = only operator actions change anything)
    for at in sorted({0, 30, 90, 200, 400, rnd.randint(0, 720)}):
        vis = [r for r in resup if r["at"] <= at]
        act = {n: f for n, lst in spans.items() for f, e in lst if f <= at and (e is None or at < e)}
        pred = O.propagate(act, vis) if act else {}; sc = O.risk_scores(pred, at) if act else {n: 0 for n in O.NODES}
        s = by(st(at, "none"))
        for nid in O.NODES:
            p = pred.get(nid); exp = "OPERATIONAL" if p is None else ("FAILED" if p["fails_at"] <= at else "AT_RISK")
            if s[nid]["status"] != exp or s[nid]["risk_score"] != sc[nid] or (p and s[nid]["fails_at"] != p["fails_at"]):
                note(seed, f"@T+{at} {nid}: api {s[nid]['status']}/{s[nid]['fails_at']}/{s[nid]['risk_score']} oracle {exp}/{p and p['fails_at']}/{sc[nid]}  ops={log}"); break
    # invariants in both modes
    for mode in ("none", "dispatch"):
        tl = c.get("/api/simulation/timeline", params={"mode": mode}).json()["entries"]
        if [e["t"] for e in tl] != sorted(e["t"] for e in tl): note(seed, f"timeline unsorted ({mode})")
        for e in tl:
            if e["kind"] in ("failure", "cascade_failure"):
                if by(st(e["t"], mode))[e["node_id"]]["status"] != "FAILED": note(seed, f"timeline says {e['node_id']} fails at {e['t']} but state ({mode}) disagrees  ops={log}")
            if e["kind"] in ("recovered", "repair_complete", "restored"):
                if by(st(e["t"], mode))[e["node_id"]]["status"] != "OPERATIONAL" and not any(x["node_id"] == e["node_id"] and x["kind"] in ("failure","cascade_failure") and x["t"] == e["t"] for x in tl):
                    note(seed, f"timeline says {e['node_id']} recovers at {e['t']} but state ({mode}) says {by(st(e['t'], mode))[e['node_id']]['status']}  ops={log}")
        for at in (0, 10, 60, 150, 400):
            a = asg(at, mode); s = st(at, mode)
            running = [t["crew"]["crew_id"] for t in a["targets"] if t["crew"] and t["crew"]["status"] != "suggested"]
            if len(running) != len(set(running)): note(seed, f"crew double-booked @{at} {mode}")
            if len({t["node_id"] for t in a["targets"]}) != len(a["targets"]): note(seed, f"duplicate target @{at} {mode}")
            failed_roots = {n["node_id"] for n in s["nodes"] if n["origin"] == "direct" and n["status"] == "FAILED"}
            targets = {t["node_id"] for t in a["targets"]}
            if not failed_roots <= targets: note(seed, f"direct failure without a repair target @{at} {mode}: {failed_roots - targets}")
            for t in a["targets"]:
                if t["crew"] and t["crew"]["completion_at"] != t["crew"]["arrival_at"] + t["crew"]["repair_min"]: note(seed, "job times inconsistent")
                if t["crew"] is None and not t["unassigned_reason"]: note(seed, f"unassigned without reason @{at} {mode}")
                if t["crew"]:
                    node = O.NODES[t["node_id"]]; cr = O.CREWS[t["crew"]["crew_id"]]
                    if t["crew"]["repair_min"] != O.repair(cr, node): note(seed, f"repair minutes wrong {t['crew']} ")
            m = s["metrics"]
            if m["operational"] + m["at_risk"] + m["failed"] != 12: note(seed, f"metrics don't partition @{at} {mode}")
            if not (0 <= m["health_pct"] <= 100): note(seed, "health out of range")
            for n in s["nodes"]:
                if n["status"] == "FAILED" and n["risk_score"] != 100: note(seed, f"failed node risk≠100 {n['node_id']}")
                if n["status"] == "OPERATIONAL" and n["fails_at"] is not None: note(seed, "operational with fails_at")
                if n["status"] == "AT_RISK" and (n["minutes_remaining"] is None or n["minutes_remaining"] <= 0): note(seed, f"at_risk with no minutes {n['node_id']}")
print(f"fuzz: {seqs} random sequences, {len(problems)} problems")
for p in problems[:15]: print("  PROBLEM", p)
srv.kill(); sys.exit(1 if problems else 0)
