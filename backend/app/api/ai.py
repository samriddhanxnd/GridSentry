"""HTTP layer for the AI features. All logic lives in app/ai/."""
from fastapi import APIRouter, Request

from app.ai import schemas as a
from app.ai.service import AIService

router = APIRouter(prefix="/api/ai", tags=["ai"])


def svc(request: Request) -> AIService:
    return request.app.state.workspaces.for_request(request).ai


@router.get("/status", response_model=a.AIStatus)
def status(request: Request):
    return svc(request).status()


@router.post("/incident", response_model=a.IncidentResponse)
def incident(body: a.IncidentRequest, request: Request):
    return svc(request).explain(body)


@router.post("/briefing", response_model=a.BriefingResponse)
def briefing(body: a.IncidentRequest, request: Request):
    return svc(request).briefing(body)


@router.post("/chat", response_model=a.ChatResponse)
def chat(body: a.ChatRequest, request: Request):
    return svc(request).chat(body)
