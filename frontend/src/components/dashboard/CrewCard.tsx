import { MapPin, Truck } from 'lucide-react'
import { duration, tones } from '../../lib'
import { useApp } from '../../state'
import { phaseLabel, type CrewState } from './crewState'

export function CrewCard({ state }: { state: CrewState }) {
  const { setCrewAvailable, busy } = useApp()
  const { crew } = state
  const off = crew.availability === 'unavailable'
  const tone = off ? 'bg-raised text-muted' : state.busy ? 'bg-accent/15 text-accent' : 'bg-ok/12 text-ok'
  const color = off ? '#94a5c0' : state.phase === 'repairing' ? tones.repair.hex : state.phase === 'en_route' ? tones.watch.hex : state.phase === 'suggested' ? '#9fb0c9' : tones.ok.hex
  return (
    <article data-testid={`crew-${crew.id}`} className="flex flex-col rounded-md border bg-raised/50 p-3 transition-colors duration-500" style={{ borderColor: state.busy ? `${color}66` : 'var(--color-line)' }}>
      <div className="flex items-center gap-2.5">
        <span className={`grid size-8 shrink-0 place-items-center rounded-md ${tone}`}><Truck size={17} /></span>
        <div className="min-w-0 flex-1"><h3 className="text-sm font-medium">{crew.name}</h3><p className="text-xs text-muted">{crew.specialization}</p></div>
        {/* Re-keyed on every change of phase, so the badge pops when a crew is dispatched, arrives or finishes. */}
        <span key={state.phase} data-testid="crew-phase" data-phase={state.phase} className="status-pop rounded-full px-2 py-0.5 text-[11px] font-medium" style={{ color, background: `${color}1f` }}>{phaseLabel[state.phase]}</span>
      </div>
      {state.progress !== undefined && <div className="mt-3" role="progressbar" aria-label={`${phaseLabel[state.phase]} progress`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(state.progress * 100)}>
        <div className="h-1.5 overflow-hidden rounded-full bg-raised"><div className="bar-fill h-full rounded-full" style={{ width: `${state.progress * 100}%`, background: color }} /></div></div>}
      <dl className="mt-3 grid flex-1 grid-cols-[auto_1fr] content-start gap-x-3 gap-y-1.5 text-xs">
        <dt className="text-muted">Location</dt><dd className="flex items-start justify-end gap-1 text-right"><MapPin size={12} className="mt-0.5 shrink-0 text-muted" />{crew.location}</dd>
        <dt className="text-muted">Skills</dt><dd className="text-right">{crew.skills.map(s => `${s}${crew.repair_capability[s] > 1 ? ` (${crew.repair_capability[s]}x time)` : ''}`).join(', ')}</dd>
        <dt className="text-muted">Assignment</dt><dd className="text-right">{state.assignment}</dd>
        <dt className="text-muted">Availability</dt><dd className={`text-right ${off ? 'text-muted' : state.busy ? 'text-accent' : 'text-ok'}`}>{state.availability}</dd>
        {crew.estimated_travel_min !== null && <><dt className="text-muted">Travel left</dt><dd className="text-right font-mono">{duration(crew.estimated_travel_min)}</dd></>}
        {crew.estimated_repair_min !== null && <><dt className="text-muted">Repair duration</dt><dd className="text-right font-mono">{duration(crew.estimated_repair_min)}</dd></>}
        {state.score !== undefined && <><dt className="text-muted">Priority score</dt><dd className="text-right font-mono">{state.score}</dd></>}
      </dl>
      <button disabled={busy} onClick={() => setCrewAvailable(crew.id, off)} className="mt-3 rounded-md border border-line px-2 py-1.5 text-xs hover:border-accent disabled:opacity-40">{off ? 'Mark available' : 'Mark unavailable'}</button>
    </article>
  )
}
