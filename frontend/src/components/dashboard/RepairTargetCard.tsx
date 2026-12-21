import { ChevronDown, ShieldCheck, ShieldAlert, ShieldX, UserCheck } from 'lucide-react'
import { useState } from 'react'
import { CrewBriefing } from '../ai/CrewBriefing'
import { clockLabel } from '../../lib'
import { useApp } from '../../state'
import type { ProtectedNode, RepairTarget } from '../../types'

const outcomes = {
  saved: { icon: ShieldCheck, cls: 'bg-ok/12 text-ok', text: (p: ProtectedNode) => `repaired before it would fail at ${clockLabel(p.fails_at)}` },
  restored_after_outage: { icon: ShieldAlert, cls: 'bg-imminent/12 text-imminent', text: (p: ProtectedNode) => `down from ${clockLabel(p.fails_at)} until the repair is done` },
  unprotected: { icon: ShieldX, cls: 'bg-down/12 text-down', text: (p: ProtectedNode) => `fails at ${clockLabel(p.fails_at)} with no crew coming` },
}
const statusLabel = { suggested: 'Suggested', en_route: 'En route', repairing: 'Repairing' }

export function RepairTargetCard({ target }: { target: RepairTarget }) {
  const { assignCrew, busy, dispatch, nodeById } = useApp()
  const [open, setOpen] = useState(target.rank === 1)
  const crew = target.crew
  const committed = crew && crew.status !== 'suggested' ? crew : null
  const [choice, setChoice] = useState('')
  const options = target.crew_options.filter(o => o.crew_id !== committed?.crew_id)
  const fallback = !committed && crew ? crew.crew_id : ''
  const selected = options.find(o => o.eligible && o.crew_id === (choice || fallback))
  // Moving a busy crew, or replacing this target's crew, is a reassignment.
  const reassign = !!committed || !!selected?.current_assignment
  return (
    <li data-testid={`target-${target.node_id}`} className="rounded-md border border-line bg-raised/50">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3 p-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-md bg-accent/15 font-mono text-lg text-accent" aria-label={`Rank ${target.rank}`}>{target.rank}</span>
        <div className="min-w-0 flex-1 basis-40">
          <h3 className="text-sm font-semibold">{target.name}</h3>
          <p className="mt-0.5 text-xs text-muted">{target.reasons.join('. ')}</p>
        </div>
        <dl className="grid min-w-0 grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 text-xs">
          <dt className="text-muted">Assigned crew</dt>
          <dd className="text-right" data-testid="assigned-crew">{crew ? <>{crew.name} <span className={crew.status === 'suggested' ? 'text-muted' : 'text-accent'}>({statusLabel[crew.status]}{crew.manual ? ', manual' : ''})</span></> : <span className="text-imminent">None</span>}</dd>
          <dt className="text-muted">Estimated arrival</dt><dd className="text-right font-mono">{crew ? clockLabel(crew.arrival_at) : 'n/a'}</dd>
          <dt className="text-muted">Estimated completion</dt><dd className="text-right font-mono">{crew ? clockLabel(crew.completion_at) : 'n/a'}</dd>
        </dl>
        <div className="w-24 text-right">
          <p className="font-mono text-2xl" data-testid="score">{target.priority_score}</p>
          <p className="text-[11px] text-muted">priority score</p>
        </div>
        <button aria-expanded={open} aria-label={`${open ? 'Hide' : 'Show'} details for ${target.name}`} onClick={() => setOpen(!open)} className="rounded-md border border-line p-2 hover:border-accent">
          <ChevronDown size={16} className={`transition-transform ${open ? 'rotate-180' : ''}`} />
        </button>
      </div>
      {target.unassigned_reason && <p className="mx-3 mb-3 rounded-md bg-imminent/12 p-2 text-xs text-imminent">{target.unassigned_reason}</p>}
      {open && (
        <div className="grid grid-cols-1 gap-5 border-t border-line p-3 text-xs lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
          <section className="min-w-0">
            <h4 className="font-semibold">Why this priority</h4>
            <ul className="mt-2 space-y-2.5">{target.factors.map(f => (
              <li key={f.key}>
                <div className="flex justify-between gap-2"><span>{f.label} <span className="text-muted">({Math.round(f.weight * 100)}% weight)</span></span><span className="font-mono">+{f.points}</span></div>
                <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-panel"><div className="h-full rounded-full bg-[#3987e5]" style={{ width: `${f.value * 100}%` }} /></div>
                <p className="mt-1 text-muted">{f.detail}</p>
              </li>
            ))}</ul>
          </section>
          <section className="min-w-0 space-y-5">
            <div>
              <h4 className="font-semibold">Infrastructure protected</h4>
              {target.infrastructure_protected.length ? <ul className="mt-2 space-y-1.5">{target.infrastructure_protected.map(p => {
                const o = outcomes[p.outcome], Icon = o.icon
                return <li key={p.node_id} className={`flex items-start gap-2 rounded-md p-2 ${o.cls}`}><Icon size={14} className="mt-px shrink-0" /><span><b>{p.name}</b>, {o.text(p)}</span></li>
              })}</ul> : <p className="mt-2 text-muted">No downstream failures depend on this repair alone right now.</p>}
            </div>
            <div>
              <h4 className="font-semibold">{committed ? 'Reassign crew' : 'Assign crew'}</h4>
              <div className="mt-2 flex gap-2">
                <select aria-label={`Crew for ${target.name}`} value={selected?.crew_id ?? ''} onChange={e => setChoice(e.target.value)} className="w-0 min-w-0 flex-1 truncate rounded-md border border-line bg-raised px-2 py-2">
                  <option value="">Choose a crew</option>
                  {options.map(o => <option key={o.crew_id} value={o.crew_id} disabled={!o.eligible}>
                    {o.name}: {o.eligible ? `${o.reason}, ${o.travel_min} min away, done ${clockLabel(o.completion_at!)}${o.current_assignment ? `, now on ${nodeById[o.current_assignment].name}` : ''}` : o.reason}
                  </option>)}
                </select>
                <button disabled={!selected || busy} onClick={() => { assignCrew(target.node_id, selected!.crew_id, reassign); setChoice('') }} className="flex items-center gap-1.5 rounded-md bg-accent px-3 font-semibold text-canvas disabled:cursor-not-allowed disabled:opacity-35"><UserCheck size={14} />{reassign ? 'Reassign' : 'Assign'}</button>
              </div>
              {selected?.current_assignment && <p className="mt-2 text-imminent">{selected.name} will leave {nodeById[selected.current_assignment].name}, and its progress there is lost.</p>}
              {committed && !selected?.current_assignment && <p className="mt-2 text-muted">{committed.name} will be released, and its progress here is lost.</p>}
              <p className="mt-2 text-muted">Takes effect at {clockLabel(dispatch.at)} on the timeline.</p>
            </div>
          </section>
        </div>
      )}
      <CrewBriefing nodeId={target.node_id} />
    </li>
  )
}
