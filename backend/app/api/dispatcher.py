"""HTTP layer for the crew dispatcher. All logic lives in services/dispatcher.py."""
from fastapi import APIRouter, Request

from app.api.routes import At
from app.models import schemas as s
from app.services.dispatcher import DispatcherService

router = APIRouter(prefix="/api/dispatcher", tags=["dispatcher"])


def svc(request: Request) -> DispatcherService:
    return request.app.state.workspaces.for_request(request).dispatcher


@router.post("/recalculate", response_model=s.DispatchResponse)
def recalculate(body: s.RecalculateRequest, request: Request):
    return svc(request).recalculate(body)


@router.get("/assignments", response_model=s.DispatchResponse)
def assignments(request: Request, at: At = 0, mode: s.ResponseMode = "dispatch"):
    return svc(request).assignments(at, mode)


@router.post("/assign", response_model=s.DispatchResponse, status_code=201)
def assign(body: s.AssignRequest, request: Request):
    return svc(request).assign(body)


@router.post("/reassign", response_model=s.DispatchResponse)
def reassign(body: s.AssignRequest, request: Request):
    return svc(request).reassign(body)
