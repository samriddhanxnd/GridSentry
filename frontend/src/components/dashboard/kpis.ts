import type { Dispatch, InfraNode, Snapshot, TimelineEntry } from '../../types'

/** Facilities at or above this criticality count as "critical", the same cut-off the backend uses for critical_infrastructure_at_risk. */
export const CRITICAL_FACILITY = 8
const BACK_TO_NORMAL = new Set(['recovered', 'repair_complete', 'restored'])
const ONSET = new Set(['risk', 'failure', 'cascade_failure'])

export interface Kpis {
  health: number
  /** Share of the network (weighted by criticality) that is failed or predicted to fail. */
  exposure: number
  topRisk: { nodeId: string; score: number } | null
  critical: { affected: number; total: number; names: string[] }
  next: { nodeId: string; minutes: number } | null
  repairs: { inProgress: number; enRoute: number }
  recovery: { pct: number; recovered: number; affected: number } | null
}

/** Everything here is read from backend responses; the only arithmetic is summing and dividing them. */
export function computeKpis(snapshot: Snapshot, nodes: InfraNode[], dispatch: Dispatch, timeline: TimelineEntry[]): Kpis {
  const crit = Object.fromEntries(nodes.map(n => [n.id, n.criticality]))
  const total = nodes.reduce((a, n) => a + n.criticality, 0)
  const hit = snapshot.nodes.filter(n => n.status !== 'OPERATIONAL')
  const exposure = total ? Math.round(100 * hit.reduce((a, n) => a + crit[n.node_id], 0) / total) : 0
  const top = hit.reduce<{ nodeId: string; score: number } | null>((b, n) => !b || n.risk_score > b.score ? { nodeId: n.node_id, score: n.risk_score } : b, null)
  const criticalNodes = nodes.filter(n => n.criticality >= CRITICAL_FACILITY)
  const criticalHit = criticalNodes.filter(n => snapshot.nodes.find(p => p.node_id === n.id)?.status !== 'OPERATIONAL')
  const atRisk = snapshot.nodes.filter(n => n.status === 'AT_RISK').sort((a, b) => a.minutes_remaining! - b.minutes_remaining! || a.node_id.localeCompare(b.node_id))[0]

  const last = new Map<string, TimelineEntry>(), affected = new Set<string>()
  for (const e of timeline) {
    if (e.t > snapshot.at) break
    if (ONSET.has(e.kind)) affected.add(e.node_id)
    if (ONSET.has(e.kind) || BACK_TO_NORMAL.has(e.kind)) last.set(e.node_id, e)
  }
  const recovered = [...affected].filter(id => BACK_TO_NORMAL.has(last.get(id)!.kind)).length
  return {
    health: snapshot.metrics.health_pct, exposure, topRisk: top && top.score > 0 ? top : null,
    critical: { affected: criticalHit.length, total: criticalNodes.length, names: criticalHit.map(n => n.name) },
    next: atRisk ? { nodeId: atRisk.node_id, minutes: atRisk.minutes_remaining! } : null,
    repairs: { inProgress: dispatch.targets.filter(t => t.crew?.status === 'repairing').length, enRoute: dispatch.targets.filter(t => t.crew?.status === 'en_route').length },
    recovery: affected.size ? { pct: Math.round(100 * recovered / affected.size), recovered, affected: affected.size } : null,
  }
}
