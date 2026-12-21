import { LoaderCircle, RefreshCw, Sparkles } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useApp } from '../../state'
import { Panel } from '../ui/Panel'
import { CrewBriefing } from './CrewBriefing'
import { Failed, SourceNote, Stale } from './shared'
import { useAi } from './store'

const rows = [
  ['what_failed', 'What failed?'], ['why', 'Why did it fail?'], ['affected', 'What is affected?'],
  ['next', 'What could fail next?'], ['time_available', 'How much time is available?'], ['most_critical', 'What is most critical?'],
] as const

export function IncidentAnalysis() {
  const { snapshot, nodeById, revision, clock, mode, playing, online } = useApp()
  const { analyses, analyse } = useAi()
  const ids = snapshot.incidents.map(i => i.failed_node)
  const [chosen, setChosen] = useState<string | null>(null)
  const known = useRef<string[]>([])
  const key = ids.join()
  // A newly simulated failure takes over the panel.
  useEffect(() => {
    const fresh = ids.filter(id => !known.current.includes(id))
    if (fresh.length) setChosen(fresh[fresh.length - 1])
    known.current = ids
  }, [key]) // eslint-disable-line
  const id = chosen && ids.includes(chosen) ? chosen : ids[0]
  const job = id ? analyses[id] : undefined
  const settled = snapshot.at === clock
  // A request that failed because the backend was down is repeated once it is back.
  useEffect(() => { if (online && id && job?.error && !job.loading) analyse(id) }, [online]) // eslint-disable-line
  const needed = !!id && settled && !playing && (!job || job.revision !== revision)
  useEffect(() => {
    if (!needed) return
    const t = setTimeout(() => analyse(id), 350)
    return () => clearTimeout(t)
  }, [needed, id, analyse])

  return (
    <Panel title="AI incident analysis" aside={id && <div className="flex flex-wrap items-center gap-3">
      {ids.length > 1 && <label className="flex items-center gap-2">Incident
        <select value={id} onChange={e => setChosen(e.target.value)} className="rounded-md border border-line bg-raised px-2 py-1 text-ink coarse:py-2.5">
          {ids.map(x => <option key={x} value={x}>{nodeById[x].name}</option>)}
        </select></label>}
      <button disabled={job?.loading} onClick={() => analyse(id)} className="flex items-center gap-1.5 rounded-md border border-line px-2.5 py-1 text-ink hover:border-accent disabled:opacity-40 coarse:py-2.5"><RefreshCw size={12} />Regenerate</button>
    </div>}>
      {!id ? (
        <div className="grid place-items-center gap-2 py-6 text-center text-sm text-muted"><Sparkles className="text-accent" />Simulate a failure and the incident analysis will appear here.</div>
      ) : !job || job.loading ? (
        <div role="status" data-testid="ai-loading" className="flex items-center gap-2 py-8 text-sm text-muted"><LoaderCircle size={16} className="animate-spin text-accent" />Analysing the {nodeById[id].name} incident…</div>
      ) : job.error ? <Failed message={job.error} onRetry={() => analyse(id)} />
      : job.result && (
        <div data-testid="ai-analysis" className="space-y-4">
          {(job.at !== clock || job.mode !== mode) && !playing && <Stale at={job.at} onUpdate={() => analyse(id)} />}
          <div className="grid gap-x-8 gap-y-4 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
            <dl className="grid min-w-0 gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              {rows.map(([k, label]) => <div key={k} className="min-w-0">
                <dt className="text-xs text-muted">{label}</dt>
                <dd className="mt-0.5 break-words">{job.result!.explanation[k]}</dd>
              </div>)}
            </dl>
            <div className="min-w-0 rounded-md border border-accent/35 bg-accent/8 p-3">
              <h3 className="text-xs text-muted">What should the response team do?</h3>
              <ol className="mt-2 list-decimal space-y-2 pl-5 text-sm">{job.result.explanation.actions.map((a, i) => <li key={i}>{a}</li>)}</ol>
            </div>
          </div>
          <SourceNote source={job.result.source} notice={job.result.notice} />
          <div data-testid="panel-briefing" className="-mx-3 -mb-3"><CrewBriefing key={id} nodeId={id} /></div>
        </div>
      )}
    </Panel>
  )
}
