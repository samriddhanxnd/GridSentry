// Mirrors backend/app/models/schemas.py
export type NodeType = 'substation' | 'water_pump' | 'treatment_plant' | 'mobile_tower' | 'hospital' | 'emergency_service' | 'traffic_control' | 'data_center'
export type Status = 'OPERATIONAL' | 'AT_RISK' | 'FAILED'
export type RecoveryStatus = 'NOT_REQUIRED' | 'AWAITING_CREW' | 'CREW_EN_ROUTE' | 'UNDER_REPAIR' | 'WAITING_ON_UPSTREAM'
export type RiskLevel = 'Low' | 'Moderate' | 'High' | 'Critical'

export interface Requirement { resource: string; providers: string[]; buffer_min: number }
export interface InfraNode {
  id: string; name: string; type: NodeType; population_served: number; criticality: number
  repair_min: number; repair_skill: string; x: number; y: number; location: string
  backup_duration_min: Record<string, number>; failure_threshold: number
  impact_score: number; downstream_count: number
  /** Incoming edges grouped for display; derived client-side from the API's edge list. */
  requires: Requirement[]
}
export interface Edge { source: string; target: string; resource: string; strength: number }
export interface Crew { id: string; name: string; specialization: string; location: string; x: number; y: number; speed_kmh: number }
export interface ScenarioMeta { id: string; name: string; description: string; roots: string[] }
export interface Topology { city: string; nodes: InfraNode[]; edges: Edge[]; crews: Crew[]; scenarios: ScenarioMeta[] }

export interface NodePrediction {
  node_id: string; status: Status; recovery_status: RecoveryStatus; origin: 'direct' | 'cascade' | null
  fails_at: number | null; minutes_remaining: number | null
  lost_dependency: string | null; cause_chain: string[]
  health: number; risk_score: number; risk_level: RiskLevel
}
export interface IncidentReport {
  id: string; failed_node: string; failed_at: number; severity: RiskLevel
  total_affected: number; directly_affected: string[]; indirectly_affected: string[]
}
export interface HistoryEntry {
  id: string; run: number; node_id: string; name: string; failed_at: number; resolved_at: number | null
  status: 'active' | 'restored' | 'cleared'; severity: RiskLevel; total_affected: number; affected: string[]
}
export interface HistoryResponse { revision: number; run: number; entries: HistoryEntry[] }
export interface Metrics { operational: number; at_risk: number; failed: number; population_at_failed_nodes: number; health_pct: number }
export interface Alert { severity: 'critical' | 'warning'; node_id: string; message: string }
export type ResponseMode = 'none' | 'dispatch'
export interface Snapshot {
  incidents: IncidentReport[]; revision: number
  at: number; mode: ResponseMode; scenario_id: string | null
  nodes: NodePrediction[]; metrics: Metrics; alerts: Alert[]
  events: { t: number; node_id: string; event: string }[]
  disclaimer: string
}
export interface ForecastPoint { t: number; failed: number; health_pct: number }
export type Forecast = Record<ResponseMode, ForecastPoint[]>

export interface Weights { downstream: number; criticality: number; urgency: number; repair_duration: number; no_alternative: number; crew_fit: number }
export interface ScoreFactor { key: keyof Weights; label: string; value: number; weight: number; points: number; detail: string }
export interface ProtectedNode { node_id: string; name: string; criticality: number; fails_at: number; outcome: 'saved' | 'restored_after_outage' | 'unprotected' }
export interface AssignedCrew {
  crew_id: string; name: string; status: 'suggested' | 'en_route' | 'repairing'; manual: boolean
  travel_min: number; repair_min: number; arrival_at: number; completion_at: number
}
export interface CrewOption {
  crew_id: string; name: string; eligible: boolean; reason: string
  travel_min: number; repair_min: number | null; completion_at: number | null; current_assignment: string | null
}
export interface RepairTarget {
  rank: number; node_id: string; name: string; priority_score: number; summary: string; reasons: string[]
  factors: ScoreFactor[]; crew: AssignedCrew | null; unassigned_reason: string | null
  infrastructure_protected: ProtectedNode[]; crew_options: CrewOption[]
}
export interface CrewStatus {
  id: string; name: string; specialization: string; skills: string[]; location: string
  availability: 'available' | 'assigned' | 'unavailable'; repair_capability: Record<string, number>
  current_assignment: string | null; estimated_travel_min: number | null; estimated_repair_min: number | null
}
export interface Dispatch { revision: number; at: number; mode: ResponseMode; weights: Weights; targets: RepairTarget[]; crews: CrewStatus[] }

export type TimelineKind = 'failure' | 'risk' | 'cascade_failure' | 'crew_dispatched' | 'crew_arrived' | 'backup_restored' | 'repair_complete' | 'restored' | 'recovered'
/** One moment in the cascade. Every minute is computed by the backend engine. */
export interface TimelineEntry {
  t: number; kind: TimelineKind; node_id: string; text: string; detail: string | null
  severity: RiskLevel | null; cause_node_id: string | null; crew_id: string | null; predicted_failure_at: number | null
}
export interface TimelineResponse { mode: ResponseMode; revision: number; horizon: number; entries: TimelineEntry[] }
