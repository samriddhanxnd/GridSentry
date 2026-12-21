import { duration } from '../../lib'
import type { CrewStatus, Dispatch, InfraNode } from '../../types'

export type CrewPhase = 'off' | 'idle' | 'suggested' | 'en_route' | 'repairing'
export const phaseLabel: Record<CrewPhase, string> = { off: 'Off duty', idle: 'Available', suggested: 'Suggested', en_route: 'En route', repairing: 'Repairing' }
export interface CrewState { crew: CrewStatus; busy: boolean; availability: string; assignment: string; rank?: number; score?: number; phase: CrewPhase; progress?: number }

export function crewStates({ dispatch, nodeById }: { dispatch: Dispatch; nodeById: Record<string, InfraNode> }): CrewState[] {
  return dispatch.crews.map(crew => {
    if (crew.availability === 'unavailable') return { crew, busy: false, phase: 'off', availability: 'Off duty', assignment: 'No assignment' }
    const target = dispatch.targets.find(t => t.crew?.crew_id === crew.id)
    if (!target?.crew) return { crew, busy: false, phase: 'idle', availability: 'Available', assignment: 'No assignment' }
    const site = nodeById[target.node_id].name, job = target.crew, t = dispatch.at
    const base = { crew, rank: target.rank, score: target.priority_score }
    if (job.status === 'suggested') return { ...base, busy: false, phase: 'suggested' as const, availability: 'Available', assignment: `Suggested: ${site}` }
    const phase = job.status === 'en_route' ? 'en_route' as const : 'repairing' as const
    const [from, span, to] = phase === 'en_route' ? [job.arrival_at - job.travel_min, job.travel_min, job.arrival_at] : [job.arrival_at, job.repair_min, job.completion_at]
    const progress = span > 0 ? Math.min(1, Math.max(0, (t - from) / (to - from))) : 1
    return { ...base, busy: true, phase, progress, assignment: site, availability: job.status === 'en_route' ? `En route, ${duration(job.arrival_at - t)} away` : `Repairing, ${duration(job.completion_at - t)} left` }
  })
}
