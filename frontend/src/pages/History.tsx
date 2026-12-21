import { ChevronDown, Search } from 'lucide-react'
import { useState } from 'react'
import { IncidentsOverTime } from '../components/charts/Charts'
import { Panel } from '../components/ui/Panel'
import { clockLabel, duration } from '../lib'
import { useApp } from '../state'
import type { RiskLevel } from '../types'

const badge: Record<RiskLevel, string> = { Critical: 'bg-down/12 text-down', High: 'bg-imminent/12 text-imminent', Moderate: 'bg-watch/12 text-watch', Low: 'bg-ok/12 text-ok' }
const statusText = { active: 'Active', restored: 'Restored', cleared: 'Cleared by reset' }

/** Every incident the simulation has recorded, from the backend. Earlier runs are kept when the simulation is reset. */
export function History() {
  const { history, select, go } = useApp()
  const [q, setQ] = useState('')
  const [severity, setSeverity] = useState('all')
  const [status, setStatus] = useState('all')
  const [open, setOpen] = useState<string | null>(null)
  const all = history?.entries ?? []
  const rows = all.filter(h => (severity === 'all' || h.severity === severity) && (status === 'all' || h.status === status) && `${h.name} ${h.node_id}`.toLowerCase().includes(q.trim().toLowerCase()))
  const field = 'rounded-md border border-line bg-raised px-3 py-2 text-sm'
  return <>
    <IncidentsOverTime />
    <Panel title="Incident history" aside={`${rows.length} of ${all.length}`}>
      <div className="mb-4 flex flex-wrap gap-2">
        <label className={`${field} flex min-w-56 flex-1 items-center gap-2`}><Search size={16} className="text-muted" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search by infrastructure name" aria-label="Search incidents" className="w-full bg-transparent outline-none" /></label>
        <select value={severity} onChange={e => setSeverity(e.target.value)} aria-label="Filter by severity" className={field}>
          <option value="all">All severities</option>{(['Critical', 'High', 'Moderate', 'Low'] as const).map(s => <option key={s}>{s}</option>)}
        </select>
        <select value={status} onChange={e => setStatus(e.target.value)} aria-label="Filter by status" className={field}>
          <option value="all">All statuses</option>{Object.entries(statusText).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      {!history ? <p role="status" className="py-8 text-center text-sm text-muted">Loading incident history…</p>
        : all.length === 0 ? <p data-testid="history-empty" className="py-8 text-center text-sm text-muted">No incidents recorded yet. Simulate a failure and it will be logged here.</p>
        : rows.length === 0 ? <div className="py-8 text-center text-sm text-muted">No incidents match these filters. <button className="text-accent" onClick={() => { setQ(''); setSeverity('all'); setStatus('all') }}>Clear filters</button></div>
        : <ul className="divide-y divide-line" data-testid="history-list">{rows.map(h => (
          <li key={h.id} data-testid={`history-${h.node_id}`}>
            <button aria-expanded={open === h.id} onClick={() => setOpen(open === h.id ? null : h.id)} className="flex w-full flex-wrap items-center gap-x-4 gap-y-1 py-3 text-left text-sm hover:bg-raised/40">
              <span className="w-14 font-mono text-xs text-muted">Run {h.run}</span>
              <span className="min-w-40 flex-1">{h.name}</span>
              <span className={`w-20 rounded-full py-0.5 text-center text-xs ${badge[h.severity]}`}>{h.severity}</span>
              <span className="w-32 text-xs text-muted">{statusText[h.status]}</span>
              <span className="w-24 font-mono text-xs text-muted">{clockLabel(h.failed_at)}</span>
              <ChevronDown size={16} className={`text-muted transition-transform ${open === h.id ? 'rotate-180' : ''}`} />
            </button>
            {open === h.id && <div className="mb-3 rounded-md bg-raised/50 p-3 text-xs">
              <p className="flex flex-wrap gap-x-6 gap-y-1 text-muted">
                <span>Failed: <b className="text-ink">{clockLabel(h.failed_at)}</b></span>
                <span>Resolved: <b className="text-ink">{h.resolved_at === null ? (h.status === 'cleared' ? 'never, cleared by reset' : 'not yet') : `${clockLabel(h.resolved_at)} (after ${duration(h.resolved_at - h.failed_at)})`}</b></span>
                <span>Downstream nodes: <b className="text-ink">{h.total_affected}</b></span>
              </p>
              <p className="mt-2 text-sm">{h.affected.length ? `Dependent infrastructure: ${h.affected.join(', ')}.` : 'No dependent infrastructure.'}</p>
              {h.run === history!.run && <button className="mt-2 text-accent underline" onClick={() => { select(h.node_id); go('network') }}>Show on the graph</button>}
            </div>}
          </li>
        ))}</ul>}
    </Panel>
  </>
}
