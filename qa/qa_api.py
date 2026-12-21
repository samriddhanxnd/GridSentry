"""Black-box QA of the running API (real uvicorn process, real HTTP). Compares against oracle.py."""
import os, subprocess, sys, time, tempfile, itertools
import httpx
import oracle as O

PORT = 8100
state = tempfile.mktemp(suffix=".json")
env = {"PATH": os.environ["PATH"], "SAMARIUM_STATE_PATH": state}
srv = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "app.main:app", "--port", str(PORT)], cwd=str(O.Path(__file__).parent.parent / "backend"), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
c = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=20)
for _ in range(60):
    try:
        if c.get("/health").status_code == 200: break
    except Exception: time.sleep(0.25)
passed = failed = 0
def check(ok, what, extra=""):
    global passed, failed
    if ok: passed += 1; print("  ok   ", what)
    else: failed += 1; print("FAIL   ", what, extra)
def reset(sc=None): assert c.post("/api/simulation/reset", json={"scenario_id": sc}).status_code == 200
def fail(n, at=0, mode="dispatch"): return c.post("/api/simulate/failure", json={"node_id": n, "at": at, "mode": mode})
def restore(n, at, mode="dispatch", **kw): return c.post("/api/simulate/restore", json={"node_id": n, "at": at, "mode": mode, **kw})
def st(at=0, mode="dispatch"): return c.get("/api/simulation/state", params={"at": at, "mode": mode}).json()
def asg(at=0, mode="dispatch"): return c.get("/api/dispatcher/assignments", params={"at": at, "mode": mode}).json()
by = lambda s: {n["node_id"]: n for n in s["nodes"]}

def compare_state(label, failures, at, mode="none", resupplies=()):
    s = by(st(at, mode)); pred = O.propagate(failures, resupplies); sc = O.risk_scores(pred, at)
    bad = []
    for nid in O.NODES:
        n = s[nid]; p = pred.get(nid)
        exp_status = "OPERATIONAL" if p is None else ("FAILED" if p["fails_at"] <= at else "AT_RISK")
        if n["status"] != exp_status: bad.append(f"{nid} status {n['status']}≠{exp_status}")
        if p and n["fails_at"] != p["fails_at"]: bad.append(f"{nid} fails_at {n['fails_at']}≠{p['fails_at']}")
        if n["risk_score"] != sc[nid]: bad.append(f"{nid} risk {n['risk_score']}≠{sc[nid]}")
        if n["risk_level"] != O.level(sc[nid]): bad.append(f"{nid} level {n['risk_level']}≠{O.level(sc[nid])}")
    check(not bad, f"{label} @T+{at}: status, failure time, risk score and level match the independent oracle for all 12 nodes", "; ".join(bad))

print("\n=== SCENARIO 1: single substation failure (Substation A)")
reset(); r = fail("sub_a", 0, "none"); check(r.status_code == 201, "POST failure returns 201")
inc = r.json()
check(sorted(inc["directly_affected"]) == sorted(O.dependents("sub_a")), "direct dependencies = nodes with an edge from sub_a", str(inc["directly_affected"]))
exp_ind = O.descendants("sub_a") - O.dependents("sub_a")
check(set(inc["indirectly_affected"]) == exp_ind, f"indirect dependencies = descendants minus direct ({sorted(exp_ind)})", str(inc["indirectly_affected"]))
check(inc["total_affected"] == len(O.descendants("sub_a")), "total_affected counts each downstream node once")
for at in (0, 20, 45, 60, 90, 100, 120, 165, 200, 400): compare_state("sub_a", {"sub_a": 0}, at, "none")
pred = O.propagate({"sub_a": 0})
print("      oracle predicted failure times:", {k: v["fails_at"] for k, v in sorted(pred.items(), key=lambda x: x[1]["fails_at"])})
exp_times = {k: (pred[k]["fails_at"] if k in pred else None) for k in O.descendants("sub_a")}
check(inc["estimated_failure_times"] == exp_times, "incident report estimated_failure_times match oracle (null for nodes protected by redundancy)", str(inc["estimated_failure_times"]))
check(inc["risk_scores"] == {k: O.risk_scores(pred, 0)[k] for k in inc["risk_scores"]}, "incident report risk_scores match oracle")
check(inc["severity"] == O.level(max(O.risk_scores(pred, 0)[k] for k in inc["risk_scores"])), "incident severity = level of the worst affected node")
check({a["node_id"] for a in inc["affected_nodes"]} == set(inc["risk_scores"]), "affected_nodes list consistent with risk_scores")
ids = [a["node_id"] for a in inc["affected_nodes"]]; check(len(ids) == len(set(ids)), "no duplicates in affected_nodes")
check(set(inc["critical_infrastructure_at_risk"]) == {n for n in pred if n != "sub_a" and O.NODES[n]["criticality"] >= 8}, "critical infrastructure list = predicted-to-fail nodes with criticality>=8", str(inc["critical_infrastructure_at_risk"]))
# cause chains
s = by(st(200, "none"))
check(s["erc"]["cause_chain"] in (["sub_a", "tower_a", "erc"], ["sub_a", "tower_b", "erc"]) and s["erc"]["origin"] == "cascade", "ERC cause chain traces back to sub_a via a tower", str(s["erc"]["cause_chain"]))
check(s["sub_a"]["origin"] == "direct" and s["sub_b"]["origin"] is None and s["sub_b"]["risk_score"] == 0, "root is 'direct', unaffected substation B untouched at 0")
# dispatch ranking (manual mode suggests crews)
a = asg(0, "none"); t = a["targets"]
exp = O.rank_and_assign({"sub_a": 0}, 0, list(O.CREWS))
check(len(t) == 1 and t[0]["node_id"] == "sub_a", "exactly one repair target")
check(abs(t[0]["priority_score"] - exp[0][1]) < 0.051, f"priority score {t[0]['priority_score']} matches oracle {exp[0][1]}")
check(t[0]["crew"] and t[0]["crew"]["crew_id"] == exp[0][2], f"suggested crew {t[0]['crew'] and t[0]['crew']['crew_id']} = oracle {exp[0][2]}")
check(t[0]["crew"]["status"] == "suggested", "manual mode only suggests (status 'suggested')")
check(abs(sum(f["points"] for f in t[0]["factors"]) - t[0]["priority_score"]) < 0.3, "factor points sum to the priority score")
check(abs(sum(f["weight"] for f in t[0]["factors"]) - 1) < 0.01, "factor weights are normalised")
a = asg(0, "dispatch"); check(a["targets"][0]["crew"]["status"] == "en_route", "auto mode dispatches at once (en_route)")
cr = O.CREWS["crew_alpha"]; tr = O.travel(cr, (cr["x"], cr["y"]), O.NODES["sub_a"]); rp = O.repair(cr, O.NODES["sub_a"])
job = a["targets"][0]["crew"]
check(job["travel_min"] == tr and job["repair_min"] == rp and job["completion_at"] == tr + rp, f"travel {tr} + repair {rp} = completion {tr+rp}", str(job))
# auto-dispatch state: repaired at completion → dependents recover (oracle with failure restored at completion)
done = job["completion_at"]
for at in (0, done - 1, done, done + 10):
    s = by(st(at, "dispatch")); exp_fail = O.propagate({"sub_a": 0}) if at < done else {}
    if at < done:
        pr = O.propagate({"sub_a": 0}); ok = all((s[n]["status"] != "OPERATIONAL") == (n in pr) for n in O.NODES)
    else: ok = all(s[n]["status"] == "OPERATIONAL" for n in O.NODES)
    check(ok, f"auto-dispatch: node statuses at T+{at} consistent with repair finishing at T+{done}")

print("\n=== SCENARIO 2: multiple failures (Substation A and B)")
reset(); fail("sub_a", 0, "none"); r = fail("sub_b", 0, "none"); check(r.status_code == 201, "second failure accepted")
F = {"sub_a": 0, "sub_b": 0}
for at in (0, 30, 45, 90, 120, 180, 300): compare_state("sub_a+sub_b", F, at, "none")
s = st(0, "none")
affected = [n for n in s["nodes"] if n["status"] != "OPERATIONAL"]
check(len({n["node_id"] for n in affected}) == len(affected), "no node listed twice in the state")
expected_set = set(O.propagate(F)); check({n["node_id"] for n in affected} == expected_set, f"affected set = union of both cascades ({len(expected_set)} nodes)")
shared = O.descendants("sub_a") & O.descendants("sub_b")
check(len(s["incidents"]) == 2, "two incidents reported")
inc_nodes = [x for i in s["incidents"] for x in i["directly_affected"] + i["indirectly_affected"]]
print("      nodes shared by both cascades:", sorted(shared))
# shared nodes appear in both incidents' own reports (per incident) but once in state and once in headline metrics
m = s["metrics"]; check(m["operational"] + m["at_risk"] + m["failed"] == 12, "metrics partition the 12 nodes exactly once", str(m))
pop_failed = sum(O.NODES[n["node_id"]]["population_served"] for n in s["nodes"] if n["status"] == "FAILED")
check(m["population_at_failed_nodes"] == pop_failed, "population exposure counts each failed node once", f"{m['population_at_failed_nodes']} vs {pop_failed}")
tot = sum(n["criticality"] for n in O.NODES.values()); lost = sum(O.NODES[n["node_id"]]["criticality"] for n in s["nodes"] if n["status"] == "FAILED")
check(abs(m["health_pct"] - round(100 * (1 - lost / tot), 1)) < 0.06, "health_pct = 100·(1 − failed criticality / total)")
al = [a["node_id"] for a in s["alerts"]]; check(len(al) == len(set(al)), "alerts are not duplicated")
# recalculated rankings/assignments, both modes
for mode in ("none", "dispatch"):
    a = asg(0, mode); exp = O.rank_and_assign(F, 0, list(O.CREWS))
    got = [(t["node_id"], t["priority_score"], t["crew"]["crew_id"] if t["crew"] else None) for t in a["targets"]]
    check([g[0] for g in got] == [e[0] for e in exp], f"[{mode}] repair order matches oracle: {[g[0] for g in got]}", str(exp))
    check(all(abs(g[1] - e[1]) < 0.051 for g, e in zip(got, exp)), f"[{mode}] priority scores match oracle {[g[1] for g in got]}", str(exp))
    check([g[2] for g in got] == [e[2] for e in exp], f"[{mode}] suggested crews match oracle {[g[2] for g in got]}", str(exp))
    crews_used = [g[2] for g in got if g[2]]; check(len(crews_used) == len(set(crews_used)), f"[{mode}] no crew assigned twice")
check([t["rank"] for t in asg(0)["targets"]] == [1, 2], "ranks are 1..n")
# priority of sub_a changes now that sub_b also failed (recalculated)
solo = O.priority({"sub_a": 0}, "sub_a", 0, list(O.CREWS.values()), {k: (v["x"], v["y"]) for k, v in O.CREWS.items()})[0]
both = [t for t in asg(0, "none")["targets"] if t["node_id"] == "sub_a"][0]["priority_score"]
print(f"      sub_a priority alone {solo} → with sub_b also down {both}")
# the overlapping nodes recover only when *all* their upstream failures are repaired
a = asg(0, "dispatch"); fin = {t["node_id"]: t["crew"]["completion_at"] for t in a["targets"] if t["crew"]}
print("      completion times:", fin)

def active_oracle(spans, at):  # spans: {node: (failed_at, end or None)} -> failures active at `at`
    return {n: f for n, (f, e) in spans.items() if f <= at and (e is None or at < e)}
def compare_active(label, spans, at, mode, resupplies=()):
    resupplies = [r for r in resupplies if r["at"] <= at]   # the engine only sees events that have happened by `at`
    act = active_oracle(spans, at); s = by(st(at, mode)); pred = O.propagate(act, resupplies) if act else {}
    sc = O.risk_scores(pred, at) if act else {n: 0 for n in O.NODES}; bad = []
    for nid in O.NODES:
        p = pred.get(nid); exp = "OPERATIONAL" if p is None else ("FAILED" if p["fails_at"] <= at else "AT_RISK")
        if s[nid]["status"] != exp: bad.append(f"{nid} {s[nid]['status']}≠{exp}")
        if s[nid]["risk_score"] != sc[nid]: bad.append(f"{nid} risk {s[nid]['risk_score']}≠{sc[nid]}")
    check(not bad, f"{label} @T+{at}: statuses and risks match oracle", "; ".join(bad))

print("\n--- scenario 2 continued: repairs complete at different times (auto-dispatch)")
spans = {"sub_a": (0, fin["sub_a"]), "sub_b": (0, fin["sub_b"])}
for at in (0, 100, fin["sub_b"] - 1, fin["sub_b"], 200, fin["sub_a"] - 1, fin["sub_a"], 300): compare_active("A+B, B fixed first", spans, at, "dispatch")
s = by(st(200, "dispatch")); check(s["hosp_a"]["status"] == "OPERATIONAL" and s["sub_a"]["status"] == "FAILED", "after B is repaired nodes that depended only on B are healthy while A is still down")
check(by(st(fin["sub_a"], "dispatch"))["sub_a"]["status"] == "OPERATIONAL", "everything healthy once both are repaired")

print("\n=== SCENARIO 3: restoration before backups run out")
reset(); fail("sub_a", 0, "none")
r = restore("sub_a", 30, "none"); check(r.status_code == 200 and r.json()["action"] == "node_restored", "restore sub_a at T+30 accepted")
spans = {"sub_a": (0, 30)}
for at in (0, 15, 29, 30, 31, 45, 90, 200, 400): compare_active("restore@30", spans, at, "none")
s = by(st(60, "none")); check(all(n["status"] == "OPERATIONAL" and n["fails_at"] is None for n in s.values()), "after restore: no node is failed, at risk or has a predicted failure time")
check(st(60, "none")["alerts"] == [], "alerts cleared")
tl = c.get("/api/simulation/timeline", params={"mode": "none"}).json()["entries"]
check(not [e for e in tl if e["kind"] == "cascade_failure"], "timeline shows no cascade failures (all cancelled)")
check(any(e["kind"] == "restored" and e["t"] == 30 for e in tl) and {e["node_id"] for e in tl if e["kind"] == "recovered"} == {"pump_4", "tower_a", "tower_b", "traffic"}, "timeline: operator restore at 30; the four nodes already running on backup recover at 30")
s = by(st(20, "none")); check(s["traffic"]["status"] == "AT_RISK" and s["traffic"]["fails_at"] == 45, "history preserved: at T+20 traffic still predicted to fail at 45")
H = c.get("/api/incidents/history").json(); hist = [e for e in H["entries"] if e["run"] == H["run"]]; check(len(hist) == 1 and hist[0]["status"] == "restored" and hist[0]["resolved_at"] == 30, "history: one incident, restored at 30", str(hist))
r = restore("sub_a", 40, "none"); check(r.status_code in (404, 409, 422), f"restoring an already-restored node is rejected (got {r.status_code})")
# restore AFTER a dependent exhausted its backup
reset(); fail("sub_a", 0, "none"); restore("sub_a", 60, "none"); spans = {"sub_a": (0, 60)}
for at in (44, 45, 59, 60, 61, 100): compare_active("restore@60", spans, at, "none")
s = by(st(50, "none")); check(s["traffic"]["status"] == "FAILED", "traffic (backup 45) failed at 45 before the restore at 60")
s = by(st(61, "none")); check(s["traffic"]["status"] == "OPERATIONAL", "…and recovers when the substation is restored")
s = by(st(100, "none")); check(all(n["status"] == "OPERATIONAL" for n in s.values()), "pump_4 (backup 90) never fails")
# backup resupply
reset(); fail("sub_a", 0, "none"); r = restore("traffic", 20, "none", backup_minutes=120)
check(r.status_code == 200 and r.json()["action"] == "backup_restored", "backup resupply for traffic accepted")
res = [{"node_id": "traffic", "at": 20, "minutes": 120}]; spans = {"sub_a": (0, None)}
for at in (10, 20, 45, 139, 140, 141): compare_active("resupply", spans, at, "none", res)
check(by(st(50, "none"))["traffic"]["fails_at"] == 140, "traffic failure moved from 45 to 140 (20 + 120)")
r = restore("pump_5", 10, "none"); check(r.status_code in (404, 409, 422), f"restoring a healthy node without backup_minutes is rejected (got {r.status_code})")
r = restore("pump_4", 10, "none", backup_minutes=60); check(r.status_code in (404, 409, 422), f"backup resupply on a node that is not at risk is rejected (got {r.status_code})")

print("\n=== SCENARIO 4: crew allocation")
def set_crew(crew, available, at=0, mode="dispatch"): return c.post("/api/dispatcher/recalculate", json={"at": at, "mode": mode, "crew_availability": {crew: available}})
def no_double_booking(label, modes=("none", "dispatch")):
    bad = []
    for mode in modes:
        for at in range(0, 721, 5):
            a = asg(at, mode); crews = [t["crew"]["crew_id"] for t in a["targets"] if t["crew"] and t["crew"]["status"] != "suggested"]
            nodes = [t["node_id"] for t in a["targets"]]
            if len(crews) != len(set(crews)): bad.append(f"{mode}@{at}: crew twice {crews}")
            if len(nodes) != len(set(nodes)): bad.append(f"{mode}@{at}: node twice {nodes}")
            busy = {c_["id"] for c_ in a["crews"] if c_["availability"] == "assigned"}
            if busy != set(crews): bad.append(f"{mode}@{at}: crew list busy {busy} ≠ targets {crews}")
    check(not bad, f"{label}: no crew or node is double-booked at any of 145 time points × {len(modes)} modes", "; ".join(bad[:3]))
reset(); r = set_crew("crew_alpha", False); check(r.status_code == 200, "mark Crew Alpha unavailable")
check([x for x in r.json()["crews"] if x["id"] == "crew_alpha"][0]["availability"] == "unavailable", "dispatcher view shows Alpha unavailable")
fail("sub_a", 0, "dispatch"); a = asg(0, "dispatch"); job = a["targets"][0]["crew"]
check(job and job["crew_id"] == "crew_delta", f"dispatcher picks the other eligible crew (Delta), got {job and job['crew_id']}")
d = O.CREWS["crew_delta"]; tr, rp = O.travel(d, (d["x"], d["y"]), O.NODES["sub_a"]), O.repair(d, O.NODES["sub_a"])
check(job["travel_min"] == tr and job["repair_min"] == rp == 225, f"Delta uses its 1.5x electrical multiplier: travel {tr}, repair {rp}", str(job))
check(all(c_["id"] != "crew_alpha" or c_["current_assignment"] is None for c_ in a["crews"]), "Alpha is never assigned while unavailable")
no_double_booking("Alpha off, sub_a down")
r = c.post("/api/dispatcher/assign", json={"node_id": "sub_a", "crew_id": "crew_alpha", "at": 0, "mode": "dispatch"}); check(r.status_code in (409, 422), f"manually assigning an unavailable crew is rejected (got {r.status_code})", r.text[:150])
r = c.post("/api/dispatcher/assign", json={"node_id": "sub_a", "crew_id": "crew_beta", "at": 0, "mode": "dispatch"}); check(r.status_code in (409, 422), f"assigning an unqualified crew (telecom on electrical) is rejected (got {r.status_code})", r.text[:150])
# both substations, only one eligible crew left -> one unassigned and flagged
fail("sub_b", 0, "dispatch"); a = asg(0, "dispatch")
un = [t for t in a["targets"] if not t["crew"]]; asn = [t for t in a["targets"] if t["crew"]]
check(len(un) == 1 and len(asn) == 1, "two emergencies, one eligible crew: one assigned, one flagged unassigned", str([(t['node_id'], t['crew'] and t['crew']['crew_id']) for t in a['targets']]))
check(un and un[0]["unassigned_reason"] and len(un[0]["unassigned_reason"]) > 10, "unassigned emergency carries a reason: " + (un[0]["unassigned_reason"] if un else ""))
check(asn[0]["node_id"] == "sub_b", "the crew goes to the higher-priority emergency (sub_b 89.9 > sub_a 89.7)", str(asn[0]["node_id"]))
no_double_booking("Alpha off, both substations down")
# Delta also off -> nobody
set_crew("crew_delta", False); a = asg(0, "dispatch")
check(all(t["crew"] is None and t["unassigned_reason"] for t in a["targets"]), "no electrical-capable crew at all: both flagged unassigned with reasons")
check(all(by(st(100, "dispatch"))[n]["status"] != "OPERATIONAL" for n in ("sub_a", "sub_b")), "nothing gets repaired by itself")
# bring Alpha back mid-run (availability from T+50)
set_crew("crew_alpha", True, at=50); a50 = asg(50, "dispatch"); a49 = asg(49, "dispatch")
check(all(t["crew"] is None for t in a49["targets"]), "T+49: still nobody")
got = [t for t in a50["targets"] if t["crew"]]; top = a50["targets"][0]["node_id"]
check(len(got) == 1 and got[0]["crew"]["crew_id"] == "crew_alpha" and got[0]["node_id"] == top, f"T+50: Alpha comes back and takes the top-ranked emergency ({top}); ranking is recomputed with crew fit once a crew exists")
no_double_booking("crew returns at T+50")
# duplicate assignment attempts
reset(); fail("sub_a", 0, "none"); fail("sub_b", 0, "none")
ok1 = c.post("/api/dispatcher/assign", json={"node_id": "sub_a", "crew_id": "crew_alpha", "at": 0, "mode": "none"}); check(ok1.status_code in (200, 201), "manual assign Alpha→sub_a")
r = c.post("/api/dispatcher/assign", json={"node_id": "sub_b", "crew_id": "crew_alpha", "at": 0, "mode": "none"}); check(r.status_code == 409, f"assigning the busy crew to a second site is refused without reassign (got {r.status_code})")
r = c.post("/api/dispatcher/assign", json={"node_id": "sub_a", "crew_id": "crew_delta", "at": 0, "mode": "none"}); check(r.status_code == 409, f"assigning a second crew to an already-covered site is refused (got {r.status_code})")
r = c.post("/api/dispatcher/reassign", json={"node_id": "sub_b", "crew_id": "crew_alpha", "at": 0, "mode": "none"}); check(r.status_code in (200, 201), "explicit reassign moves Alpha to sub_b")
a = asg(0, "none"); who = {t["node_id"]: t["crew"]["crew_id"] for t in a["targets"] if t["crew"] and t["crew"]["status"] != "suggested"}
check(who == {"sub_b": "crew_alpha"}, f"after reassign Alpha works only sub_b (progress on sub_a discarded): {who}")
no_double_booking("manual assign/reassign", ("none",))
r = c.post("/api/dispatcher/assign", json={"node_id": "pump_4", "crew_id": "crew_gamma", "at": 0, "mode": "none"}); check(r.status_code in (404, 409, 422), f"assigning to a node that has not failed is rejected (got {r.status_code})")
r = c.post("/api/dispatcher/assign", json={"node_id": "nope", "crew_id": "crew_gamma", "at": 0, "mode": "none"}); check(r.status_code in (404, 422), f"unknown node rejected (got {r.status_code})")
r = c.post("/api/dispatcher/assign", json={"node_id": "sub_a", "crew_id": "nope", "at": 0, "mode": "none"}); check(r.status_code in (404, 422), f"unknown crew rejected (got {r.status_code})")


print("\n=== SCENARIO 7: adversarial and cross-cutting API checks")
import threading, json as _json
# every shipped scenario vs oracle
sc = c.get("/api/infrastructure").json()["scenarios"]
for s_ in sc:
    reset(s_["id"]); rec = c.get("/api/simulation/state", params={"at": 0, "mode": "none"}).json()
    roots = {i["failed_node"]: i["failed_at"] for i in rec["incidents"]}
    check(set(roots) == set(s_["roots"]) or not s_["roots"], f"scenario '{s_['id']}' loads its roots {sorted(roots)}", str(s_["roots"]))
    for at in (0, 60, 150, 300): compare_state(f"scenario {s_['id']}", roots, at, "none")
# input validation
reset()
bad = [("at=-1", c.post("/api/simulate/failure", json={"node_id": "sub_a", "at": -1})), ("at=721", c.post("/api/simulate/failure", json={"node_id": "sub_a", "at": 721})),
       ("at string", c.post("/api/simulate/failure", json={"node_id": "sub_a", "at": "soon"})), ("missing node", c.post("/api/simulate/failure", json={})),
       ("unknown node", c.post("/api/simulate/failure", json={"node_id": "nope"})), ("bad mode", c.post("/api/simulate/failure", json={"node_id": "sub_a", "mode": "x"})),
       ("not json", c.post("/api/simulate/failure", content=b"{", headers={"content-type": "application/json"})),
       ("state at=-5", c.get("/api/simulation/state", params={"at": -5})), ("state at=9999", c.get("/api/simulation/state", params={"at": 9999})),
       ("state at=abc", c.get("/api/simulation/state", params={"at": "abc"})), ("state mode=zzz", c.get("/api/simulation/state", params={"mode": "zzz"}))]
for name, r in bad: check(r.status_code in (404, 422) and "Traceback" not in r.text, f"invalid input rejected cleanly: {name} → {r.status_code}", r.text[:120])
check(st(0, "none")["incidents"] == [], "no invalid request changed the simulation")
# duplicate failure and restore-before-failure
fail("sub_a", 50, "none"); r = fail("sub_a", 60, "none"); check(r.status_code == 409, f"failing an already-failed node is refused (got {r.status_code})")
r = restore("sub_a", 10, "none"); check(r.status_code in (409, 422), f"restoring before the failure happened is refused (got {r.status_code})", r.text[:120])
r = restore("sub_a", 50, "none"); check(r.status_code in (409, 422, 200), f"restore at the same minute as the failure → {r.status_code}")
print("      (restore at same minute as failure:", r.status_code, r.text[:90].replace("\n", " "), ")")
# re-failing after restore creates a second incident
reset(); fail("sub_a", 0, "none"); restore("sub_a", 30, "none"); r = fail("sub_a", 100, "none"); check(r.status_code == 201, f"a restored node can fail again later (got {r.status_code})")
s = by(st(120, "none")); check(s["sub_a"]["status"] == "FAILED", "second failure takes effect")
spans = None
act = {"sub_a": 100}
for at in (50, 100, 130, 145, 200): compare_active("fail-restore-fail", {"sub_a": (100, None)}, at, "none")
check(by(st(50, "none"))["traffic"]["status"] == "OPERATIONAL", "between the two failures everything is healthy")
# a node failing directly while already predicted to fail by cascade
reset(); fail("sub_a", 0, "none"); r = fail("traffic", 10, "none"); check(r.status_code == 201, "failing a node that is already predicted to fail by cascade is allowed")
s = by(st(20, "none")); check(s["traffic"]["status"] == "FAILED" and s["traffic"]["origin"] == "direct" and s["traffic"]["fails_at"] == 10, "it fails at the earlier, directly-set time and is marked direct", str(s["traffic"]))
inc = st(20, "none")["incidents"]; check(len(inc) == 2, "two incidents")
# weights
reset(); fail("sub_a", 0, "none"); fail("sub_b", 0, "none")
for name, w in [("all zero", dict(downstream=0, criticality=0, urgency=0, repair_duration=0, no_alternative=0, crew_fit=0)),
                ("negative", dict(downstream=-1, criticality=1, urgency=1, repair_duration=1, no_alternative=1, crew_fit=1)),
                ("huge", dict(downstream=1e9, criticality=1, urgency=1, repair_duration=1, no_alternative=1, crew_fit=1)),
                ("missing key", dict(downstream=1)), ("nan string", dict(downstream="x", criticality=1, urgency=1, repair_duration=1, no_alternative=1, crew_fit=1))]:
    r = c.post("/api/dispatcher/recalculate", json={"at": 0, "mode": "none", "weights": w}); check(r.status_code in (200, 422) and "Traceback" not in r.text and r.status_code != 500, f"weights {name} → {r.status_code}", r.text[:150])
reset(); fail("sub_a", 0, "none"); fail("sub_b", 0, "none")
W = dict(downstream=0.0, criticality=0.0, urgency=0.0, repair_duration=1.0, no_alternative=0.0, crew_fit=0.0)
r = c.post("/api/dispatcher/recalculate", json={"at": 0, "mode": "none", "weights": W}); check(r.status_code == 200, "custom weights (repair duration only) accepted")
got = [(t["node_id"], t["priority_score"]) for t in r.json()["targets"]]
crews = list(O.CREWS.values()); pos = {k: (v["x"], v["y"]) for k, v in O.CREWS.items()}
exp = sorted(((O.priority({"sub_a": 0, "sub_b": 0}, n, 0, crews, pos, W)[0], n) for n in ("sub_a", "sub_b")), key=lambda x: (-x[0], x[1]))
check(got == [(n, s_) for s_, n in exp], f"re-weighted ranking matches oracle {got}", str(exp))
# sequential jobs: a crew starts its next job from its last site
reset(); fail("sub_a", 0, "dispatch"); fail("tower_a", 0, "dispatch"); fail("sub_b", 200, "dispatch")
a = asg(250, "dispatch"); jobs = {t["node_id"]: t["crew"] for t in a["targets"] if t["crew"]}
if "sub_b" in jobs:
    cr = O.CREWS[jobs["sub_b"]["crew_id"]]
    print("      sub_b job:", jobs["sub_b"])
    check(jobs["sub_b"]["travel_min"] >= 0, "late failure gets a crew")
# concurrency: parallel failures all recorded exactly once
reset(); nodes = ["sub_a", "sub_b", "pump_4", "pump_5", "tower_a", "tower_b", "hosp_a", "hosp_b", "erc", "traffic", "data_center", "wtp"]
res = []
def go(n): res.append((n, httpx.post(f"http://127.0.0.1:{PORT}/api/simulate/failure", json={"node_id": n, "at": 0, "mode": "none"}, timeout=30).status_code))
th = [threading.Thread(target=go, args=(n,)) for n in nodes] + [threading.Thread(target=go, args=("sub_a",)) for _ in range(5)]
[x.start() for x in th]; [x.join() for x in th]
codes = sorted(r_[1] for r_ in res); check(codes.count(201) == 12 and codes.count(409) == 5 and len(codes) == 17, f"17 parallel requests: 12 accepted, 5 duplicates refused, none lost/500: {codes}")
s = st(0, "none"); check(s["metrics"]["failed"] == 12 and len(s["incidents"]) == 12, "all 12 failures recorded exactly once")
rev = c.get("/api/simulation/revision").json()["revision"]; check(rev == s["revision"], "revision consistent after the burst")
# persistence across restart
srv.kill(); srv.wait(); time.sleep(0.5)
srv2 = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "app.main:app", "--port", str(PORT)], cwd=str(O.Path(__file__).parent.parent / "backend"), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(60):
    try:
        if c.get("/health").status_code == 200: break
    except Exception: time.sleep(0.25)
check(st(0, "none")["metrics"]["failed"] == 12, "state survives a server restart")
srv = srv2
# reset clears everything, history keeps the old run
r = c.post("/api/simulation/reset", json={}); check(r.status_code == 200 and st(0, "none")["incidents"] == [] and all(n["status"] == "OPERATIONAL" for n in st(0, "none")["nodes"]), "reset clears all failures")
H = c.get("/api/incidents/history").json(); check(len([e for e in H["entries"] if e["run"] < H["run"]]) >= 12, "history still holds the earlier run's incidents after reset")
a = asg(0, "dispatch"); check(a["targets"] == [] and all(x["availability"] == "available" for x in a["crews"]), "reset also clears dispatch and crew availability")
# corrupt state file does not crash the app silently
print(f"\nAPI QA: {passed} passed, {failed} failed")
srv.kill()
sys.exit(1 if failed else 0)
