"""
Checks model output against the context it was given, before it reaches the user.

This catches the failure that matters most here: a time or deadline the engine never
produced. It is a targeted check and not a proof that every sentence is correct.
"""
import re

_CLOCK = re.compile(r"\bT\s*\+\s*(\d{1,2}):(\d{2})\b", re.I)
_DURATION = re.compile(
    r"(?<![\d.:])(?:(\d+(?:\.\d+)?)[\s-]*(?:hours?|hrs?|h)\b(?:[\s,]*(?:and\s+)?(\d+)[\s-]*(?:minutes?|mins?|m)\b)?"
    r"|(\d+)[\s-]*(?:minutes?|mins?)\b)", re.I)


def times_in(text: str) -> tuple[set[int], set[int]]:
    clocks = {int(h) * 60 + int(m) for h, m in _CLOCK.findall(text)}
    durations = set()
    for hours, extra, minutes in _DURATION.findall(text):
        durations.add(int(minutes) if minutes else round(float(hours) * 60) + int(extra or 0))
    return clocks, durations


def invented_times(output: str, context: str) -> bool:
    out_clocks, out_durations = times_in(output)
    ctx_clocks, ctx_durations = times_in(context)
    return not (out_clocks <= ctx_clocks and out_durations <= ctx_durations)


def names_other_crew(output: str, allowed: set[str], all_crews: set[str]) -> bool:
    low = output.lower()
    return any(c.lower() in low for c in all_crews - allowed)


# ---------------------------------------------------------------- name/time pairing

def _minutes(text) -> set[int]:
    return times_in(text)[0] if isinstance(text, str) else set()


def node_times(context: dict) -> dict[str, set[int]]:
    """Clock times the engine attached to each named node: predicted failure, failure, repair arrival and completion."""
    facts: dict[str, set[int]] = {}

    def add(name, times):
        if isinstance(name, str) and times:
            facts.setdefault(name, set()).update(times)

    def own_times(d: dict) -> set[int]:
        found: set[int] = set()
        for k, v in d.items():
            if isinstance(v, str):
                found |= _minutes(v)
        return found

    def walk(x):
        if isinstance(x, list):
            for i in x:
                walk(i)
        elif isinstance(x, dict):
            if isinstance(x.get("repair"), str):                    # a repair target: crew times belong to the site
                add(x["repair"], own_times(x) | (own_times(x["crew"]) if isinstance(x.get("crew"), dict) else set()))
            elif isinstance(x.get("if_this_fails"), str):
                add(x["if_this_fails"], own_times(x))
            elif isinstance(x.get("name"), str):
                add(x["name"], own_times(x))
            for k, v in x.items():
                if k != "crew":
                    walk(v)
    walk(context)
    if isinstance(context.get("failed_node"), dict):
        add(context["failed_node"].get("name"), own_times(context["failed_node"]))
    return facts


_SENTENCE = re.compile(r"[^.;\n]+(?:\.(?=\d)[^.;\n]*)*")


def misattributed_times(output: str, context: dict, names: set[str]) -> bool:
    """True when a sentence ties a clock time to a node that the engine never gave that time."""
    facts = node_times(context)
    always = _minutes(str(context.get("simulation_time", ""))) | _minutes(str(context.get("at", "")))
    for w in context.get("what_if", []) if isinstance(context.get("what_if"), list) else []:
        always |= _minutes(str(w.get("at", "")))
    ordered = sorted(names, key=len, reverse=True)
    for sentence in _SENTENCE.findall(output):
        clocks = times_in(sentence)[0] - always
        if not clocks:
            continue
        named, rest = [], sentence.lower()
        for n in ordered:                      # longest first, so "Water Pump 4" is not also read as another node
            if n.lower() in rest:
                named.append(n)
                rest = rest.replace(n.lower(), " ")
        if named and not clocks <= set().union(*(facts.get(n, set()) for n in named)):
            return True
    return False
