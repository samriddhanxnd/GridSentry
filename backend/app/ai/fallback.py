"""Deterministic explanations built from the same context the model receives. No network."""
import re


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def incident(ctx: dict) -> dict:
    root, repair = ctx["failed_node"]["name"], ctx["repair"]
    aff = ctx["affected_infrastructure"]
    down = [n for n in aff if n["status"] == "FAILED"]
    pending = sorted((n for n in aff if n["status"] == "AT_RISK"), key=lambda n: (n["predicted_failure"], n["name"]))
    safe = [n["name"] for n in aff if n["status"] == "OPERATIONAL"]
    why = [f"{root} was failed in the simulation; no physical cause is modelled."]
    why += [f"{n['name']} went offline after losing {n['lost_dependency']} ({' > '.join(n['failure_path'])})." for n in down]
    affected = []
    if down: affected.append(f"Offline: {_join([n['name'] for n in down])}.")
    if pending: affected.append(f"At risk: {_join([n['name'] for n in pending])}.")
    if safe: affected.append(f"Running with elevated risk: {_join(safe)}.")
    ranked = sorted(aff, key=lambda n: (-int(n["criticality"].split("/")[0]), -int(n["risk"].split("/")[0]), n["name"]))
    actions = []
    crew = repair.get("crew")
    if crew and crew["status"] == "suggested":
        actions.append(f"Dispatch {crew['name']} to {root}. Estimated completion {crew['completion']}.")
    elif crew:
        actions.append(f"Keep {crew['name']} on {root}. Estimated completion {crew['completion']}.")
    else:
        actions.append(f"Secure a crew for {root}: {repair['no_crew_because']}.")
    late = [p["name"] for p in repair["protects"] if p["outcome"] != "saved"]
    if late: actions.append(f"Prepare contingency cover for {_join(late)}: the current plan does not prevent their outage.")
    if pending: actions.append(f"Check backup supply at {pending[0]['name']}, the next predicted failure.")
    return {
        "what_failed": f"{root} is offline. Incident severity: {ctx['severity']}.",
        "why": " ".join(why),
        "affected": " ".join(affected) or "No downstream infrastructure is affected.",
        "next": " ".join(f"{n['name']} at {n['predicted_failure']}." for n in pending[:3]) or "No further failures are predicted from the current state.",
        "time_available": f"{pending[0]['time_until_failure']} until {pending[0]['name']} is predicted to fail." if pending else "No failure countdown is running.",
        "most_critical": f"{ranked[0]['name']} (criticality {ranked[0]['criticality']}, risk {ranked[0]['risk']})." if ranked else f"{root} itself (criticality {ctx['failed_node']['criticality']}).",
        "actions": actions,
    }


def briefing(ctx: dict) -> str:
    root, repair = ctx["failed_node"]["name"], ctx["repair"]
    pending = sorted((n for n in ctx["affected_infrastructure"] if n["status"] == "AT_RISK"), key=lambda n: (n["predicted_failure"], n["name"]))
    down = [n["name"] for n in ctx["affected_infrastructure"] if n["status"] == "FAILED"]
    parts = [f"Emergency Alert: {root} has failed."]
    if down: parts.append(f"{_join(down)} {'is' if len(down) == 1 else 'are'} already offline.")
    if pending:
        parts.append(f"{_join([n['name'] for n in pending])} {'is' if len(pending) == 1 else 'are'} at risk.")
        parts.append(f"Next predicted failure: {pending[0]['name']} in {pending[0]['time_until_failure']}.")
    rank = repair["priority_rank"]
    parts.append(f"Restore {root} as the highest-priority intervention." if rank == 1 else f"Restoring {root} is priority {rank} in the current repair order.")
    crew = repair.get("crew")
    if not crew: parts.append(f"No crew is assigned: {repair['no_crew_because']}.")
    elif crew["status"] == "suggested": parts.append(f"{crew['name']} is recommended. Estimated completion {crew['completion']} if dispatched now.")
    elif crew["status"] == "en_route": parts.append(f"{crew['name']} is en route. Arrival {crew['arrival']}, estimated completion {crew['completion']}.")
    else: parts.append(f"{crew['name']} is on site. Estimated completion {crew['completion']}.")
    return " ".join(parts)


def chat(question: str, ctx: dict) -> str:
    q = question.lower()
    what_ifs = ctx.get("what_if", [])
    ranking = ctx["repair_ranking"]
    if what_ifs:
        out = []
        for w in what_ifs:
            name = w["if_this_fails"]
            if w["already_failed"]:
                hit = [n for n in ctx["nodes"] if n["name"] != name and name in n.get("failure_path", [])]
                lines = [f"{n['name']} " + (f"fails at {n['predicted_failure']} (in {n['time_until_failure']})" if n["status"] == "AT_RISK" else f"failed at {n['failed_at']}") for n in hit if n["status"] != "OPERATIONAL"]
                out.append(f"{name} has already failed." + (" As a result: " + "; ".join(lines) + "." if lines else " No other failures are currently attributed to it."))
            elif w["would_fail"]:
                out.append(f"If {name} fails at {w['at']}: " + "; ".join(f"{x['name']} fails at {x['predicted_failure']} (in {x['time_until_failure']})" for x in w["would_fail"]) + ". This assumes no repairs or backup resupply.")
            else:
                out.append(f"If {name} fails at {w['at']}, no additional infrastructure is predicted to fail.")
            safe = w.get("downstream_but_not_predicted_to_fail")
            if safe: out.append(f"Downstream but not predicted to fail: {_join(safe)}.")
        return " ".join(out)
    if "hospital" in q:
        hs = sorted((n for n in ctx["nodes"] if n["type"] == "hospital"), key=lambda n: (-int(n["risk"].split("/")[0]), n["name"]))
        if int(hs[0]["risk"].split("/")[0]) == 0:
            return "No hospital is currently at risk."
        return "Highest risk first. " + " ".join(f"{h['name']}: risk {h['risk']}, " + (f"predicted to fail at {h['predicted_failure']} (in {h['time_until_failure']})." if h["status"] == "AT_RISK" else f"offline since {h['failed_at']}." if h["status"] == "FAILED" else "operational, no failure predicted.") for h in hs)
    crew = next((c["name"] for c in ctx["crews"] if re.search(rf"\b{re.escape(c['name'].split()[-1].lower())}\b", q)), None)
    if crew:
        t = next((t for t in ranking if t.get("crew", {}).get("name") == crew), None)
        if not t: return f"{crew} has no current or suggested assignment."
        why = "; ".join(f"{f['detail']} (+{f['points']:g})" for f in t["score_factors"][:3])
        how = "assigned by an operator" if t["crew"]["assigned_by_operator"] else "suggested by the dispatcher" if t["crew"]["status"] == "suggested" else "assigned by the dispatcher"
        return f"{crew} is {how} to {t['repair']}, which is priority {t['priority_rank']} with a score of {t['priority_score']:g}/100. Main reasons: {why}. Estimated completion {t['crew']['completion']}."
    if any(w in q for w in ("prevent", "which repair", "repair first", "cascad")):
        if not ranking: return "There are no active failures to repair."
        best = max(ranking, key=lambda t: (len(t["protects"]), -t["priority_rank"]))
        saved = [p["name"] for p in best["protects"] if p["outcome"] == "saved"]
        tail = f" With the current crew plan, {_join(saved)} would be repaired in time." if saved else " With the current crew plan, none would be repaired before failing."
        if not best["protects"]: return "No active repair is currently holding back a downstream failure."
        return f"Repairing {best['repair']} addresses the most cascading failures: {_join([p['name'] for p in best['protects']])}." + tail
    if "how many" in q or "at risk" in q or "status" in q:
        c = ctx["counts"]
        risky = [n["name"] for n in ctx["nodes"] if n["status"] == "AT_RISK"]
        verb = "node is" if c["at_risk"] == 1 else "nodes are"
        return f"At {ctx['simulation_time']}, {c['at_risk']} {verb} at risk" + (f": {_join(risky)}." if risky else ".") + f" {c['failed']} failed and {c['operational']} operational."
    return ("Without Bedrock I can answer questions about: what happens if a named node fails, which hospital is most at risk, "
            "why a crew is assigned, which repair prevents the most cascading failures, and how many nodes are at risk.")
