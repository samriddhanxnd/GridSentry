"""Read-only views of what was saved: versions, incident log, dispatch decisions."""
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.models import schemas as s
from app.services.simulation import NotFound

router = APIRouter(prefix="/api/audit", tags=["audit"])


class VersionsResponse(s.BaseModel):
    versions: list[s.VersionInfo]


class IncidentLogResponse(s.BaseModel):
    items: list[s.IncidentLogItem]


class AssignmentLogResponse(s.BaseModel):
    items: list[s.AssignmentLogItem]


@router.get("/versions", response_model=VersionsResponse)
def versions(request: Request, limit: Annotated[int, Query(ge=1, le=100)] = 20):
    """Saved snapshots, newest first. Local storage keeps only the latest; DynamoDB keeps them all (subject to its TTL)."""
    return VersionsResponse(versions=request.app.state.workspaces.for_request(request).simulation.repo.versions(limit))


@router.get("/incidents", response_model=IncidentLogResponse)
def incident_log(request: Request, node_id: str | None = None, run: Annotated[int | None, Query(ge=1)] = None):
    sim = request.app.state.workspaces.for_request(request).simulation
    if node_id is not None and node_id not in sim.graph:
        raise NotFound(f"Unknown node '{node_id}'")
    return IncidentLogResponse(items=sim.repo.incident_log(node_id, run))


@router.get("/assignments", response_model=AssignmentLogResponse)
def assignment_log(request: Request, crew_id: str | None = None, run: Annotated[int | None, Query(ge=1)] = None):
    sim = request.app.state.workspaces.for_request(request).simulation
    if crew_id is not None and crew_id not in {c.id for c in sim.topology.crews}:
        raise NotFound(f"Unknown crew '{crew_id}'")
    return AssignmentLogResponse(items=sim.repo.assignment_log(crew_id, run))
