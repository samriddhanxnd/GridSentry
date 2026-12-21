"""Orchestrates context -> Bedrock -> guard, with a deterministic fallback on any failure."""
import json
from typing import Callable, TypeVar

from pydantic import ValidationError

from app.ai import fallback, guard
from app.ai import schemas as a
from app.ai.context import ContextBuilder, clock
from app.ai.provider import AIUnavailable, TextModel

T = TypeVar("T")

BASE = """You are GridSentry, an infrastructure incident analyst and emergency response briefing assistant for a city infrastructure simulation.
Rules:
- Use only the facts in the JSON data. It comes from the simulation engine and dispatcher, which are authoritative.
- Never invent, estimate or adjust failure predictions, times, durations, risk scores, priority ranks or crew assignments. Quote times exactly as they appear.
- If the data does not contain the answer, say so.
- A crew with status "suggested" has not been dispatched.
- Be concise, professional and operational. Plain text, no markdown."""

INCIDENT = """Explain this incident to the response team. Return only a JSON object with these keys:
"what_failed", "why", "affected", "next", "time_available", "most_critical" (each a string of 1-2 short sentences)
and "actions" (an array of 2-4 short imperative strings saying what the response team should do)."""

BRIEFING = """Write an operational radio-style briefing for the crew on this repair, in at most 90 words.
Start with "Emergency Alert:". Cover what failed, what is at risk, the time available, and the crew's task.
Only call it the highest-priority intervention if priority_rank is 1. Name no crew other than the one in repair.crew."""

CHAT = """Answer the operator's question in at most 120 words, using the current simulation data.
For "what if" questions use only the what_if results, which the engine computed for this question.
You cannot change the simulation or dispatch crews."""


class Rejected(Exception):
    pass


class AIService:
    def __init__(self, context: ContextBuilder, model: TextModel | None):
        self.ctx, self.model = context, model
        self.crew_names = {c.name for c in context.sim.topology.crews}
        self.node_names = {n.name for n in context.sim.topology.nodes}

    def status(self) -> a.AIStatus:
        return a.AIStatus(configured=self.model is not None, model=getattr(self.model, "model_id", None))

    def _run(self, task: str, data: dict, parse: Callable[[str, str], T], offline: Callable[[], T], extra: str = ""):
        if self.model is None:
            return offline(), "fallback", "Bedrock is not configured on the backend."
        payload = json.dumps(data, indent=1, ensure_ascii=False)
        try:
            raw = self.model.complete(BASE, f"{task}\n\n<data>\n{payload}\n</data>{extra}")
            if guard.invented_times(raw, payload) or guard.misattributed_times(raw, data, self.node_names):
                raise Rejected
            return parse(raw, payload), "bedrock", None
        except AIUnavailable as e:
            return offline(), "fallback", str(e)
        except (Rejected, ValueError, ValidationError):
            return offline(), "fallback", "The Bedrock response did not pass the check against simulation data."

    def explain(self, req: a.IncidentRequest) -> a.IncidentResponse:
        data = self.ctx.incident(req.node_id, req.at, req.mode)

        def parse(raw: str, _: str) -> a.Explanation:
            start, end = raw.find("{"), raw.rfind("}")
            if start < 0 or end < start:
                raise Rejected
            return a.Explanation.model_validate_json(raw[start:end + 1])

        result, source, notice = self._run(INCIDENT, data, parse, lambda: a.Explanation(**fallback.incident(data)))
        return a.IncidentResponse(node_id=req.node_id, at=req.at, mode=req.mode, explanation=result, source=source, notice=notice)

    def briefing(self, req: a.IncidentRequest) -> a.BriefingResponse:
        data = self.ctx.incident(req.node_id, req.at, req.mode)
        crew = data["repair"].get("crew")
        allowed = {crew["name"]} if crew else set()

        def parse(raw: str, _: str) -> str:
            if guard.names_other_crew(raw, allowed, self.crew_names):
                raise Rejected
            if data["repair"]["priority_rank"] != 1 and "highest-priority" in raw.lower().replace(" priority", "-priority"):
                raise Rejected
            return raw

        text, source, notice = self._run(BRIEFING, data, parse, lambda: fallback.briefing(data))
        return a.BriefingResponse(node_id=req.node_id, at=req.at, mode=req.mode, briefing=text, source=source, notice=notice)

    def chat(self, req: a.ChatRequest) -> a.ChatResponse:
        data = self.ctx.simulation(req.at, req.mode)
        mentioned = self.ctx.mentioned_nodes(req.question)
        if mentioned and any(w in req.question.lower() for w in ("if ", "what if", "fails", "fail?", "goes down", "lose")):
            data["what_if"] = [self.ctx.what_if(n, req.at, req.mode) for n in mentioned[:3]]
        history = "".join(f"\n{t.role}: {t.text}" for t in req.history[-6:])
        extra = (f"\n\nEarlier conversation, for reference only (the data above is current):{history}" if history else "")
        extra += f"\n\nOperator question: {req.question}"
        answer, source, notice = self._run(CHAT, data, lambda raw, _: raw, lambda: fallback.chat(req.question, data), extra)
        return a.ChatResponse(answer=answer, at=req.at, time=clock(req.at), source=source, notice=notice)
