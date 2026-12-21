import { Bell, ChevronDown, MapPin, ShieldCheck, Sparkles, UserRound, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { BRAND } from '../../config'
import { tones } from '../../lib'
import { useApp } from '../../state'
import { useAi } from '../ai/store'
import { alertKey, useNotify } from '../notify/store'

export function Header() {
  const { topology, snapshot, go, select, settings } = useApp()
  const { aiStatus } = useAi()
  const { notes, dismissNote, dismissAllNotes, dismissedAlerts, dismissAlert, dismissAllAlerts } = useNotify()
  const [open, setOpen] = useState<'alerts' | 'user' | null>(null)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const click = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(null) }
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(null) }
    document.addEventListener('mousedown', click); document.addEventListener('keydown', key)
    return () => { document.removeEventListener('mousedown', click); document.removeEventListener('keydown', key) }
  }, [])

  const { failed, at_risk } = snapshot.metrics
  const tone = failed ? tones.down : at_risk ? tones.watch : tones.ok
  const status = failed ? 'Critical' : at_risk ? 'Degraded' : 'All systems normal'
  const incidents = snapshot.incidents.length
  const alerts = snapshot.alerts.filter(a => !dismissedAlerts.has(alertKey(a)))
  const count = alerts.length + notes.length
  const menu = 'absolute right-0 top-12 z-30 rounded-lg border border-line bg-raised shadow-xl'
  return (
    <header className="flex min-h-14 flex-wrap items-center gap-x-5 gap-y-2 border-b border-line bg-panel px-4 py-2">
      <button onClick={() => go('overview')} className="flex items-center gap-2.5 xl:w-52">
        <span className="grid size-8 place-items-center rounded-md bg-accent text-canvas"><ShieldCheck size={20} /></span>
        <span className="text-left leading-tight">
          <span className="block text-base font-bold [font-stretch:118%]">{BRAND.name}</span>
          <span className="block text-[11px] text-muted">{BRAND.project}</span>
        </span>
      </button>
      <div className={`flex items-center gap-2 rounded-full px-3 py-1 text-xs font-medium ${tone.bg} ${tone.text}`}>
        <span className="size-2 rounded-full bg-current" />{status}
      </div>
      <div className="hidden items-center gap-1.5 text-sm text-muted lg:flex"><MapPin size={15} />{topology.city}</div>
      <div className="text-sm text-muted"><span className="font-mono text-ink">{incidents}</span> active {incidents === 1 ? 'incident' : 'incidents'}</div>
      {aiStatus && <div data-testid="ai-chip" title={aiStatus.configured ? `Amazon Bedrock, model ${aiStatus.model}` : (import.meta.env.DEV ? 'Bedrock is not configured on the backend, so AI features use built-in summaries. Set BEDROCK_MODEL_ID and AWS credentials to turn it on.' : 'Amazon Bedrock is not enabled here, so AI features use built-in summaries.')}
        className={`hidden items-center gap-1.5 rounded-full px-3 py-1 text-xs sm:flex ${aiStatus.configured ? 'bg-accent/15 text-accent' : 'bg-raised text-muted'}`}><Sparkles size={13} />{aiStatus.configured ? 'AI: Bedrock' : 'AI: built-in summaries'}</div>}
      <div ref={ref} className="ml-auto flex items-center gap-2">
        <div className="relative">
          <button aria-label={`Notifications, ${count} items`} aria-expanded={open === 'alerts'} onClick={() => setOpen(open === 'alerts' ? null : 'alerts')} className="relative rounded-md p-2 hover:bg-raised">
            <Bell size={19} />
            {count > 0 && <span data-testid="bell-count" className="absolute right-0.5 top-0.5 grid min-w-4 place-items-center rounded-full bg-down px-1 text-[10px] font-semibold text-white">{count}</span>}
          </button>
          {open === 'alerts' && (
            <div className={`${menu} max-h-[70vh] w-80 max-w-[calc(100vw-1rem)] overflow-y-auto p-1`}>
              <div className="flex items-center justify-between px-2 pb-1 pt-2 text-xs text-muted"><span>Active alerts</span>
                {alerts.length > 0 && <button className="text-accent" onClick={dismissAllAlerts}>Dismiss all</button>}</div>
              {alerts.length === 0 && <p className="px-2 pb-2 text-sm text-muted">No active alerts at this point in the simulation.</p>}
              {alerts.map(a => (
                <div key={alertKey(a)} data-testid="alert-item" className="flex items-start gap-1 rounded-md hover:bg-panel">
                  <button onClick={() => { select(a.node_id); go('network'); setOpen(null) }} className="flex min-w-0 flex-1 gap-2 p-2 text-left text-xs">
                    <span className={`mt-1 size-2 shrink-0 rounded-full ${a.severity === 'critical' ? 'bg-down' : 'bg-watch'}`} />{a.message}
                  </button>
                  <button aria-label={`Dismiss alert for ${a.node_id}`} onClick={() => dismissAlert(alertKey(a))} className="m-1 rounded p-1 text-muted hover:text-ink"><X size={13} /></button>
                </div>
              ))}
              <div className="mt-1 flex items-center justify-between border-t border-line px-2 pb-1 pt-2 text-xs text-muted"><span>Recent changes</span>
                {notes.length > 0 && <button className="text-accent" onClick={dismissAllNotes}>Dismiss all</button>}</div>
              {notes.length === 0 && <p className="px-2 pb-2 text-sm text-muted">Nothing new since you opened the dashboard.</p>}
              {notes.map(n => (
                <div key={n.id} data-testid="note-item" className="flex items-start gap-1 rounded-md hover:bg-panel">
                  <button onClick={() => { select(n.nodeId); go('network'); setOpen(null) }} className="flex min-w-0 flex-1 gap-2 p-2 text-left text-xs">
                    <span className={`mt-1 size-2 shrink-0 rounded-full ${n.kind === 'incident' ? 'bg-down' : n.kind === 'warning' ? 'bg-watch' : 'bg-ok'}`} />
                    <span>{n.text}<span className="ml-2 font-mono text-[10px] text-muted">{n.clock}</span></span>
                  </button>
                  <button aria-label="Dismiss" onClick={() => dismissNote(n.id)} className="m-1 rounded p-1 text-muted hover:text-ink"><X size={13} /></button>
                </div>
              ))}
            </div>
          )}
        </div>
        <div className="relative">
          <button aria-label="User profile" aria-expanded={open === 'user'} onClick={() => setOpen(open === 'user' ? null : 'user')} className="flex items-center gap-2 rounded-md p-1.5 hover:bg-raised">
            <span className="grid size-8 place-items-center rounded-full border border-line bg-raised"><UserRound size={17} /></span>
            <span className="hidden text-sm sm:inline">{settings.operator || 'Operator'}</span>
            <ChevronDown size={14} className="text-muted" />
          </button>
          {open === 'user' && (
            <div className={`${menu} w-48 p-1`}>
              <button className="w-full rounded-md p-2 text-left text-sm hover:bg-panel" onClick={() => { go('settings'); setOpen(null) }}>Edit profile and settings</button>
              <button className="w-full rounded-md p-2 text-left text-sm hover:bg-panel" onClick={() => { go('history'); setOpen(null) }}>View incident history</button>
            </div>
          )}
        </div>
      </div>
    </header>
  )
}
