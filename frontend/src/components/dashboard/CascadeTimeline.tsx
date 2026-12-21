import { CircleCheck, CircleX, Gauge, Truck, TriangleAlert, Wrench, Zap, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { clockLabel } from '../../lib'
import { useApp } from '../../state'
import type { TimelineEntry, TimelineKind } from '../../types'
import { Panel } from '../ui/Panel'

const look: Record<TimelineKind, { icon: LucideIcon; color: string }> = {
  failure: { icon: Zap, color: '#f75d64' }, cascade_failure: { icon: CircleX, color: '#f75d64' },
  risk: { icon: TriangleAlert, color: '#f2cc3d' },
  crew_dispatched: { icon: Truck, color: '#4c8dff' }, crew_arrived: { icon: Wrench, color: '#4c8dff' },
  backup_restored: { icon: Gauge, color: '#2fbf71' }, repair_complete: { icon: CircleCheck, color: '#2fbf71' },
  restored: { icon: CircleCheck, color: '#2fbf71' }, recovered: { icon: CircleCheck, color: '#2fbf71' },
}
const colorOf = (e: TimelineEntry) => e.kind === 'risk' ? (e.severity === 'Critical' ? '#fb8b32' : e.severity === 'High' ? '#f2cc3d' : '#9fb0c9') : look[e.kind].color
const isCrew = (k: TimelineKind) => k === 'crew_dispatched' || k === 'crew_arrived'

/** The cascade in order, as computed by the engine. Entries after the clock are predictions. */
export function CascadeTimeline() {
  const { timeline, clock, setClock, setPlaying, select, go, page } = useApp()
  const [crews, setCrews] = useState(true)
  const box = useRef<HTMLOListElement>(null), now = useRef<HTMLLIElement>(null)
  const entries = (timeline?.entries ?? []).filter(e => crews || !isCrew(e.kind))
  const split = entries.findIndex(e => e.t > clock)
  const past = split === -1 ? entries.length : split

  // Keep the "now" line in view when the clock moves. Only the list scrolls, never the page.
  useEffect(() => {
    if (!box.current || !now.current) return
    box.current.scrollTop = Math.max(0, now.current.offsetTop - box.current.clientHeight / 2)
  }, [clock, timeline])

  const nowRow = <li ref={now} key="now" aria-label={`Now, ${clockLabel(clock)}`} className="relative my-1 flex items-center gap-2 text-[11px] font-semibold text-accent">
    <span className="num w-16 shrink-0 text-right">Now</span><span className="h-px flex-1 bg-accent/60" /><span className="num">{clockLabel(clock)}</span></li>
  const rows = entries.map((e, i) => {
    const { icon: Icon } = look[e.kind], c = colorOf(e), future = i >= past
    return <li key={`${e.t}-${e.kind}-${e.node_id}-${e.crew_id ?? ''}`} className={`row-in ${future ? 'opacity-80' : ''}`}>
      <button data-testid="timeline-entry" data-kind={e.kind} data-t={e.t} data-future={future || undefined}
        onClick={() => { setPlaying(false); setClock(e.t); select(e.node_id); if (page === 'overview') go('network') }}
        className="group flex w-full items-start gap-2 rounded-md px-1 py-1.5 text-left hover:bg-raised/70">
        <span className="num w-16 shrink-0 pt-0.5 text-right text-xs text-muted">T+{String(e.t).padStart(2, '0')} min</span>
        <span className="relative mt-0.5 grid size-6 shrink-0 place-items-center rounded-full border" style={{ borderColor: c, color: c, background: future ? 'transparent' : `${c}22` }}><Icon size={13} aria-hidden /></span>
        <span className="min-w-0 flex-1">
          <span className="block text-sm leading-snug">{e.text}{e.kind === 'risk' && e.severity && <span className="ml-2 rounded-full px-1.5 py-px text-[10px] font-medium" style={{ color: c, background: `${c}1f` }}>{e.severity}</span>}</span>
          {e.detail && <span className="block text-xs text-muted">{e.detail}</span>}
        </span>
        {future && <span className="mt-1 shrink-0 text-[10px] text-muted">predicted</span>}
      </button></li>
  })
  rows.splice(past, 0, nowRow)

  return (
    <Panel title="Cascading failure timeline" aside={
      <span className="flex items-center gap-3"><span>{entries.length} events, from the simulation engine</span>
        <label className="flex items-center gap-1.5 coarse:min-h-11"><input type="checkbox" checked={crews} onChange={e => setCrews(e.target.checked)} className="accent-[#5b9dff] coarse:size-5" />Crew moments</label></span>}>
      {!timeline ? <p className="py-6 text-center text-sm text-muted">Loading timeline…</p>
        : timeline.entries.length === 0 ? <p data-testid="timeline-empty" className="py-8 text-center text-sm text-muted">No cascade yet. Simulate a failure on the graph to see how it spreads over time.</p>
        : <ol ref={box} aria-label="Cascading failure timeline" className="relative max-h-[26rem] space-y-0.5 overflow-y-auto pr-1">{rows}</ol>}
    </Panel>
  )
}
