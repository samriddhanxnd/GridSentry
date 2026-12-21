from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_MIN = 720  # length of the simulated timeline (12 h)


class NodeType(str, Enum):
    SUBSTATION = "substation"
    WATER_PUMP = "water_pump"
    TREATMENT_PLANT = "treatment_plant"
    MOBILE_TOWER = "mobile_tower"
    HOSPITAL = "hospital"
    EMERGENCY_SERVICE = "emergency_service"
    TRAFFIC_CONTROL = "traffic_control"
    DATA_CENTER = "data_center"


class Status(str, Enum):
    OPERATIONAL = "OPERATIONAL"
    AT_RISK = "AT_RISK"
    FAILED = "FAILED"


class RecoveryStatus(str, Enum):
    NOT_REQUIRED = "NOT_REQUIRED"
    AWAITING_CREW = "AWAITING_CREW"
    CREW_EN_ROUTE = "CREW_EN_ROUTE"
    UNDER_REPAIR = "UNDER_REPAIR"
    WAITING_ON_UPSTREAM = "WAITING_ON_UPSTREAM"


class RiskLevel(str, Enum):
    LOW = "Low"
    MODERATE = "Moderate"
    HIGH = "High"
    CRITICAL = "Critical"


ResponseMode = Literal["none", "dispatch"]


# ---------------------------------------------------------------- static topology

class InfraNode(BaseModel):
    id: str
    name: str
    type: NodeType
    criticality: int = Field(ge=1, le=10)
    # Minutes the node survives after losing each dependency type. Missing = 0 (fails at once).
    backup_duration_min: dict[str, int] = {}
    # A dependency is lost once this share of its supply has failed. See propagation.py.
    failure_threshold: float = Field(default=0.75, gt=0, le=1)
    population_served: int = Field(default=0, ge=0)
    repair_min: int = Field(default=60, gt=0)
    repair_skill: str = "general"
    x: float = 0
    y: float = 0
    location: str = ""

    @model_validator(mode="after")
    def non_negative_backups(self):
        if any(v < 0 for v in self.backup_duration_min.values()):
            raise ValueError(f"{self.id}: backup durations cannot be negative")
        return self


class Dependency(BaseModel):
    source: str
    destination: str
    dependency_type: str
    strength: float = Field(default=1.0, gt=0, le=1)
    # Edges into the same node that share a group can stand in for each other.
    # Without a group, edges of the same dependency_type are grouped together.
    redundancy_group: str | None = None


class Crew(BaseModel):
    id: str
    name: str
    specialization: str = ""
    location: str = ""
    x: float
    y: float
    speed_kmh: float = Field(gt=0)
    available: bool = True
    # skill -> repair-time multiplier. 1.0 is a specialist; 1.5 takes 50% longer.
    repair_capability: dict[str, float]

    @model_validator(mode="after")
    def positive_multipliers(self):
        if any(v < 1 for v in self.repair_capability.values()):
            raise ValueError(f"{self.id}: repair-time multipliers must be at least 1.0")
        return self


class Weights(BaseModel):
    """Relative weights of the priority formula. They are normalised, so they need not sum to 1."""
    model_config = ConfigDict(extra="forbid")
    downstream: float = Field(default=0.15, ge=0, allow_inf_nan=False)
    criticality: float = Field(default=0.30, ge=0, allow_inf_nan=False)
    urgency: float = Field(default=0.20, ge=0, allow_inf_nan=False)
    repair_duration: float = Field(default=0.10, ge=0, allow_inf_nan=False)
    no_alternative: float = Field(default=0.15, ge=0, allow_inf_nan=False)
    crew_fit: float = Field(default=0.10, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def not_all_zero(self):
        if sum(self.model_dump().values()) <= 0:
            raise ValueError("At least one weight must be greater than 0")
        return self


class Scenario(BaseModel):
    id: str
    name: str
    description: str
    roots: list[str]


class Topology(BaseModel):
    city: str
    nodes: list[InfraNode]
    edges: list[Dependency]
    crews: list[Crew] = []
    scenarios: list[Scenario] = []


# ---------------------------------------------------------------- simulation inputs

class Failure(BaseModel):
    node_id: str
    failed_at: int
    restored_at: int | None = None  # set by an operator restore


class Resupply(BaseModel):
    """Backup supply restored (e.g. generator refuelled): good for `minutes` from `at`."""
    node_id: str
    at: int
    minutes: int


class ManualAssignment(BaseModel):
    node_id: str
    crew_id: str
    at: int


class AvailabilityChange(BaseModel):
    crew_id: str
    available: bool
    at: int


class HistoryEntry(BaseModel):
    """One incident in the log. Entries from earlier runs are kept when the simulation is reset."""
    id: str
    run: int
    node_id: str
    name: str
    failed_at: int
    resolved_at: int | None
    status: Literal["active", "restored", "cleared"]  # cleared = removed by a reset while still active
    severity: RiskLevel
    total_affected: int
    affected: list[str]


class SimulationRecord(BaseModel):
    """Everything that is persisted. All predictions are derived from this."""
    rev: int = 0   # bumped on every save; lets clients detect changes made elsewhere
    run: int = 1   # incremented by every reset
    archive: list[HistoryEntry] = []
    failures: list[Failure] = []
    resupplies: list[Resupply] = []
    assignments: list[ManualAssignment] = []
    availability: list[AvailabilityChange] = []
    weights: Weights = Weights()
    scenario_id: str | None = None


# ---------------------------------------------------------------- API requests

class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FailureRequest(Request):
    node_id: str
    at: int = Field(default=0, ge=0, le=MAX_MIN)
    mode: ResponseMode = "none"


class RestoreRequest(FailureRequest):
    backup_minutes: int | None = Field(
        default=None, gt=0, le=10080,
        description="Omit to repair a failed node. Provide to restore an at-risk node's backup supply.")


class ResetRequest(Request):
    scenario_id: str | None = None


# ---------------------------------------------------------------- API responses

class NodeState(BaseModel):
    node_id: str
    type: NodeType
    status: Status
    criticality: int
    backup_duration_min: dict[str, int]
    failure_threshold: float
    recovery_status: RecoveryStatus
    origin: Literal["direct", "cascade"] | None
    fails_at: int | None
    minutes_remaining: int | None
    lost_dependency: str | None
    cause_chain: list[str]
    health: int
    risk_score: int
    risk_level: RiskLevel


class AffectedNode(BaseModel):
    node_id: str
    name: str
    status: Status
    risk_score: int
    risk_level: RiskLevel
    estimated_failure_at: int | None


class IncidentReport(BaseModel):
    id: str
    failed_node: str
    failed_at: int
    directly_affected: list[str]
    indirectly_affected: list[str]
    affected_nodes: list[AffectedNode]  # in dependency order
    risk_scores: dict[str, int]
    estimated_failure_times: dict[str, int | None]
    total_affected: int
    critical_infrastructure_at_risk: list[str]
    severity: RiskLevel


class Metrics(BaseModel):
    operational: int
    at_risk: int
    failed: int
    population_at_failed_nodes: int
    health_pct: float


class Alert(BaseModel):
    severity: Literal["critical", "warning"]
    node_id: str
    message: str


class Event(BaseModel):
    t: int
    node_id: str
    event: str


class StateResponse(BaseModel):
    at: int
    mode: ResponseMode
    scenario_id: str | None
    nodes: list[NodeState]
    metrics: Metrics
    alerts: list[Alert]
    incidents: list[IncidentReport]
    events: list[Event]
    revision: int = 0
    disclaimer: str = "Simulation on fictional data. Not a real-world engineering prediction."


class FailureResponse(IncidentReport):
    state: StateResponse


class RestoreResponse(BaseModel):
    node_id: str
    action: Literal["node_restored", "backup_restored"]
    state: StateResponse


class HistoryResponse(BaseModel):
    revision: int
    run: int
    entries: list[HistoryEntry]  # newest first


class VersionInfo(BaseModel):
    rev: int
    run: int
    saved_at: str | None
    scenario_id: str | None
    failures: int
    assignments: int


class IncidentLogItem(BaseModel):
    run: int
    node_id: str
    failed_at: int
    resolved_at: int | None
    status: Literal["active", "restored", "cleared"]
    severity: RiskLevel | None = None
    total_affected: int | None = None


class AssignmentLogItem(BaseModel):
    run: int
    kind: Literal["assign", "availability"]
    at: int
    crew_id: str
    node_id: str | None = None
    available: bool | None = None


class RevisionResponse(BaseModel):
    revision: int


TimelineKind = Literal["failure", "risk", "cascade_failure", "crew_dispatched", "crew_arrived",
                       "backup_restored", "repair_complete", "restored", "recovered"]


class TimelineEntry(BaseModel):
    """One moment in the cascade, with the minute at which the engine says it happens."""
    t: int
    kind: TimelineKind
    node_id: str
    text: str
    detail: str | None = None
    severity: RiskLevel | None = None       # risk level the engine assigns at this moment
    cause_node_id: str | None = None        # the upstream node whose loss triggered this
    crew_id: str | None = None
    predicted_failure_at: int | None = None  # for "risk" entries


class TimelineResponse(BaseModel):
    mode: ResponseMode
    revision: int
    horizon: int = MAX_MIN
    entries: list[TimelineEntry]


class IncidentsResponse(BaseModel):
    at: int
    mode: ResponseMode
    incidents: list[IncidentReport]


class InfrastructureNode(InfraNode):
    impact_score: float
    downstream_count: int


class InfrastructureResponse(BaseModel):
    city: str
    nodes: list[InfrastructureNode]
    edges: list[Dependency]
    crews: list[Crew]
    scenarios: list[Scenario]


class ForecastPoint(BaseModel):
    t: int
    failed: int
    health_pct: float


class ForecastResponse(BaseModel):
    none: list[ForecastPoint]
    dispatch: list[ForecastPoint]


# ---------------------------------------------------------------- dispatcher API

class RecalculateRequest(Request):
    at: int = Field(default=0, ge=0, le=MAX_MIN)
    mode: ResponseMode = "dispatch"
    weights: Weights | None = Field(default=None, description="Replace the scoring weights.")
    crew_availability: dict[str, bool] | None = Field(
        default=None, description="Mark crews available or unavailable from `at` onwards.")


class AssignRequest(Request):
    node_id: str
    crew_id: str
    at: int = Field(default=0, ge=0, le=MAX_MIN)
    mode: ResponseMode = "dispatch"


class ScoreFactor(BaseModel):
    key: str
    label: str
    value: float   # 0-1, before weighting
    weight: float  # normalised, sums to 1 across factors
    points: float  # contribution to the 0-100 priority score
    detail: str


class ProtectedNode(BaseModel):
    node_id: str
    name: str
    criticality: int
    fails_at: int
    outcome: Literal["saved", "restored_after_outage", "unprotected"]


class AssignedCrew(BaseModel):
    crew_id: str
    name: str
    status: Literal["suggested", "en_route", "repairing"]
    manual: bool
    travel_min: int
    repair_min: int
    arrival_at: int
    completion_at: int


class CrewOption(BaseModel):
    crew_id: str
    name: str
    eligible: bool
    reason: str
    travel_min: int
    repair_min: int | None
    completion_at: int | None
    current_assignment: str | None


class RepairTarget(BaseModel):
    rank: int
    node_id: str
    name: str
    priority_score: float
    summary: str
    reasons: list[str]
    factors: list[ScoreFactor]
    crew: AssignedCrew | None
    unassigned_reason: str | None
    infrastructure_protected: list[ProtectedNode]
    crew_options: list[CrewOption]


class CrewStatus(BaseModel):
    id: str
    name: str
    specialization: str
    skills: list[str]
    location: str
    availability: Literal["available", "assigned", "unavailable"]
    repair_capability: dict[str, float]
    current_assignment: str | None
    estimated_travel_min: int | None  # remaining travel to the current assignment
    estimated_repair_min: int | None  # total repair time for the current assignment


class DispatchResponse(BaseModel):
    at: int
    mode: ResponseMode
    weights: Weights
    revision: int = 0
    targets: list[RepairTarget]
    crews: list[CrewStatus]
