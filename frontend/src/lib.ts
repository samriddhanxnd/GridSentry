import { Building2, Droplets, FlaskConical, RadioTower, Server, Siren, TrafficCone, Zap, type LucideIcon } from 'lucide-react'
import type { NodePrediction, NodeType } from './types'

export const typeMeta: Record<NodeType, { label: string; icon: LucideIcon }> = {
  substation: { label: 'Substation', icon: Zap },
  water_pump: { label: 'Water pump', icon: Droplets },
  treatment_plant: { label: 'Treatment plant', icon: FlaskConical },
  mobile_tower: { label: 'Cell tower', icon: RadioTower },
  hospital: { label: 'Hospital', icon: Building2 },
  emergency_service: { label: 'Emergency service', icon: Siren },
  traffic_control: { label: 'Traffic control', icon: TrafficCone },
  data_center: { label: 'Data center', icon: Server },
}
export type Tone = 'ok' | 'watch' | 'imminent' | 'down' | 'repair'
export const tones: Record<Tone, { label: string; hex: string; text: string; bg: string }> = {
  ok: { label: 'Operational', hex: '#2fbf71', text: 'text-ok', bg: 'bg-ok/12' },
  watch: { label: 'At risk', hex: '#f2cc3d', text: 'text-watch', bg: 'bg-watch/12' },
  imminent: { label: 'Critical', hex: '#fb8b32', text: 'text-imminent', bg: 'bg-imminent/12' },
  down: { label: 'Failed', hex: '#f75d64', text: 'text-down', bg: 'bg-down/12' },
  repair: { label: 'Under repair', hex: '#4c8dff', text: 'text-repair', bg: 'bg-repair/15' },
}
/** At risk becomes Critical once an hour or less remains. */
export function toneOf(p: NodePrediction): Tone {
  if (p.recovery_status === 'UNDER_REPAIR') return 'repair'
  if (p.status === 'FAILED') return 'down'
  if (p.status === 'AT_RISK') return (p.minutes_remaining ?? 0) <= 60 ? 'imminent' : 'watch'
  return 'ok'
}
export const clockLabel = (min: number) => `T+${String(Math.floor(min / 60)).padStart(2, '0')}:${String(min % 60).padStart(2, '0')}`
export const duration = (min: number) => min < 60 ? `${min} min` : `${Math.floor(min / 60)} h${min % 60 ? ` ${min % 60} min` : ''}`

/** Every node that depends, directly or through others, on `id`. Follows the backend's dependency edges. */
export function downstreamOf(edges: { source: string; target: string }[], id: string): Set<string> {
  const next = new Map<string, string[]>()
  for (const e of edges) next.set(e.source, [...(next.get(e.source) ?? []), e.target])
  const seen = new Set<string>(), stack = [id]
  while (stack.length) for (const n of next.get(stack.pop()!) ?? []) if (!seen.has(n)) { seen.add(n); stack.push(n) }
  seen.delete(id)
  return seen
}
