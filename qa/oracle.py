"""
Independent re-derivation of GridSentry's numbers, written from the documented rules (README / module docstrings),
NOT by importing the engine. Propagation is a minute-by-minute simulation, deliberately a different algorithm from
the engine's priority-queue implementation, so agreement is meaningful.
"""
import json, math
from pathlib import Path

SEED = json.loads((Path(__file__).parent.parent / "backend/app/data/seed.json").read_text())
NODES = {n["id"]: n for n in SEED["nodes"]}
CREWS = {c["id"]: c for c in SEED["crews"]}
EDGES = SEED["edges"]
HORIZON = 720

def groups(node_id):
    g = {}
    for e in EDGES:
        if e["destination"] == node_id:
            g.setdefault(e.get("redundancy_group") or e["dependency_type"], []).append(e)
    return g

def providers(node_id): return {e["source"] for e in EDGES if e["destination"] == node_id}
def dependents(node_id): return {e["destination"] for e in EDGES if e["source"] == node_id}
def descendants(node_id):
    seen, stack = set(), [node_id]
    while stack:
        for d in dependents(stack.pop()):
            if d not in seen: seen.add(d); stack.append(d)
    return seen - {node_id}

def propagate(failures, resupplies=()):
    """failures: {node: failed_at}. Returns {node: {"fails_at", "direct", "lost_at"}} stepping minute by minute."""
    fails, info, lost = {}, {}, {}   # node -> failure minute; (node, group) -> minute lost
    deadline = {}
    for t in range(0, HORIZON + 1):
        changed = True
        while changed:
            changed = False
            for n, ft in failures.items():
                if n not in fails and ft <= t:
                    fails[n] = ft; info[n] = {"fails_at": ft, "direct": True, "lost_at": None}; changed = True
            for nid, node in NODES.items():
                if nid in fails: continue
                for gname, edges in groups(nid).items():
                    if (nid, gname) not in lost:
                        share = sum(e["strength"] for e in edges if fails.get(e["source"], 10**9) <= t) / len(edges)
                        if share + 1e-9 >= node["failure_threshold"]:
                            lost[(nid, gname)] = t
                            dep = edges[0]["dependency_type"]
                            d = t + node["backup_duration_min"].get(dep, 0)
                            for r in sorted(resupplies, key=lambda r: (r["at"], r["minutes"])):
                                if r["node_id"] == nid and t <= r["at"] < d: d = max(d, r["at"] + r["minutes"])
                            deadline[(nid, gname)] = d
                    if (nid, gname) in deadline and deadline[(nid, gname)] <= t:
                        fails[nid] = deadline[(nid, gname)]
                        info[nid] = {"fails_at": fails[nid], "direct": False, "lost_at": lost[(nid, gname)]}; changed = True; break
    return info

def risk_scores(pred, now):
    roots = [n for n, p in pred.items() if p["direct"]]
    affected = set(roots)
    for r in roots: affected |= descendants(r)
    memo = {}
    def score(n):
        if n in memo: return memo[n]
        if n not in affected: memo[n] = 0; return 0
        node, p = NODES[n], pred.get(n)
        if p and p["fails_at"] <= now: memo[n] = 100; return 100
        exposure = 0.0
        for edges in groups(n).values():
            tot = sum(e["strength"] * (1.0 if e["source"] in pred else score(e["source"]) / 200) for e in edges)
            exposure = max(exposure, tot / len(edges))
        if p is None and exposure == 0: memo[n] = 0; return 0
        urgency = 0.0 if p is None else max(0.0, 1 - (p["fails_at"] - now) / 240)
        failing = len([s for s in providers(n) if s in pred])
        raw = 100 * (0.35 * exposure + 0.25 * node["criticality"] / 10 + 0.25 * urgency + 0.15 * min(1.0, failing / 3))
        if p is None: raw *= 0.6
        memo[n] = min(100, math.floor(raw + 0.5)); return memo[n]
    return {n: score(n) for n in NODES}

def level(s): return "Critical" if s >= 75 else "High" if s >= 50 else "Moderate" if s >= 25 else "Low"

IMPORTANCE = {"hospital": 1.0, "emergency_service": 1.0, "treatment_plant": .85, "substation": .8, "water_pump": .75,
              "data_center": .7, "mobile_tower": .65, "traffic_control": .55}
DEFAULT_W = {"criticality": .30, "urgency": .20, "downstream": .15, "no_alternative": .15, "repair_duration": .10, "crew_fit": .10}

def travel(crew, pos, node): return math.ceil(math.hypot(pos[0] - node["x"], pos[1] - node["y"]) / crew["speed_kmh"] * 60)
def repair(crew, node):
    m = crew["repair_capability"].get(node["repair_skill"]); return None if m is None else math.ceil(node["repair_min"] * m)

def priority(failures, target, now, crews, positions, weights=DEFAULT_W, resupplies=()):
    base = propagate(failures, resupplies)
    without = propagate({k: v for k, v in failures.items() if k != target}, resupplies)
    protects = sorted(((n, p["fails_at"]) for n, p in base.items() if n != target and (n not in without or without[n]["fails_at"] > p["fails_at"])), key=lambda x: (x[1], x[0]))
    imp = lambda n: NODES[n]["criticality"] / 10 * IMPORTANCE[NODES[n]["type"]]
    top = max([target] + [n for n, _ in protects], key=lambda n: (imp(n), n == target, n))
    if not protects: urg = 0.0
    elif protects[0][1] <= now: urg = 1.0
    else: urg = max(0.0, 1 - (protects[0][1] - now) / 240)
    node = NODES[target]
    deps = sorted(dependents(target) - {target}); stranded = 0
    for d in deps:
        for edges in groups(d).values():
            srcs = {e["source"] for e in edges}
            if target in srcs and not any(s not in base for s in srcs): stranded += 1; break
    alt = 1.0 if not deps else stranded / len(deps)
    fits = []
    for c in crews:
        if repair(c, node) is not None:
            fits.append((-(0.6 * (1 - min(travel(c, positions[c["id"]], node), 60) / 60) + 0.4 / c["repair_capability"][node["repair_skill"]]), c["id"]))
    fit = -min(fits)[0] if fits else 0.0
    f = {"downstream": min(1, len(protects) / 5), "criticality": imp(top), "urgency": urg,
         "repair_duration": 1 - min(node["repair_min"], 240) / 240, "no_alternative": alt, "crew_fit": fit}
    return round(100 * sum(weights[k] * v for k, v in f.items()) / sum(weights.values()), 1), f, protects

def rank_and_assign(failures, now, crew_ids, weights=DEFAULT_W):
    crews = [CREWS[c] for c in sorted(crew_ids)]
    pos = {c["id"]: (c["x"], c["y"]) for c in crews}
    scored = sorted(((priority(failures, t, now, crews, pos, weights)[0], t) for t in failures), key=lambda x: (-x[0], x[1]))
    busy, out = set(), []
    for score, t in scored:
        node = NODES[t]
        opts = [(now + travel(c, pos[c["id"]], node) + repair(c, node), c["id"]) for c in crews if c["id"] not in busy and repair(c, node) is not None]
        pick = min(opts)[1] if opts else None
        if pick: busy.add(pick)
        out.append((t, score, pick))
    return out
