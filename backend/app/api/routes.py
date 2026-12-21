"""HTTP layer only: parse the request, call the service, return its result."""
from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.models import schemas as s
from app.services.simulation import SimulationService

router = APIRouter(prefix="/api")

At = Annotated[int, Query(ge=0, le=s.MAX_MIN, description="Simulated minutes since T=0")]


def svc(request: Request) -> SimulationService:
    return request.app.state.workspaces.for_request(request).simulation


@router.post("/simulate/failure", response_model=s.FailureResponse, status_code=201)
def simulate_failure(body: s.FailureRequest, request: Request):
    return svc(request).fail(body)


@router.post("/simulate/restore", response_model=s.RestoreResponse)
def simulate_restore(body: s.RestoreRequest, request: Request):
    return svc(request).restore(body)


@router.get("/infrastructure", response_model=s.InfrastructureResponse)
def infrastructure(request: Request):
    return svc(request).infrastructure()


@router.get("/incidents", response_model=s.IncidentsResponse)
def incidents(request: Request, at: At = 0, mode: s.ResponseMode = "none"):
    state = svc(request).state(at, mode)
    return s.IncidentsResponse(at=at, mode=mode, incidents=state.incidents)


@router.get("/incidents/history", response_model=s.HistoryResponse)
def incident_history(request: Request):
    """Every incident in this run, plus those from earlier runs (kept across resets)."""
    return svc(request).history()


@router.get("/simulation/revision", response_model=s.RevisionResponse)
def simulation_revision(request: Request):
    """Cheap change detector for polling: the number changes whenever the simulation is modified."""
    return s.RevisionResponse(revision=svc(request).revision())


@router.get("/simulation/state", response_model=s.StateResponse)
def simulation_state(request: Request, at: At = 0, mode: s.ResponseMode = "none"):
    return svc(request).state(at, mode)


@router.get("/simulation/timeline", response_model=s.TimelineResponse)
def simulation_timeline(request: Request, mode: s.ResponseMode = "dispatch"):
    """The whole cascade in time order: when each node loses supply, fails and recovers, and when crews move."""
    return svc(request).timeline(mode)


@router.post("/simulation/reset", response_model=s.StateResponse)
def simulation_reset(request: Request, body: s.ResetRequest | None = None):
    return svc(request).reset(body.scenario_id if body else None)


@router.get("/simulation/forecast", response_model=s.ForecastResponse)
def simulation_forecast(request: Request):
    """Failed-node count and health over the whole timeline, with and without crews (for the charts)."""
    return svc(request).forecast()
