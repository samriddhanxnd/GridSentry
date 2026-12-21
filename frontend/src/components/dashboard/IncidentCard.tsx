import { duration, toneOf, tones, typeMeta } from '../../lib'
import { useApp } from '../../state'
import type { NodePrediction } from '../../types'

export function IncidentCard({ incident }: { incident: NodePrediction }) {
  const { snapshot, nodeById, select, selectedId } = useApp()
  const node = nodeById[incident.node_id]
  const affected = snapshot.nodes.filter(n => n.origin === 'cascade' && n.cause_chain[0] === node.id)
  const next = affected.filter(n => n.status === 'AT_RISK').sort((a, b) => a.minutes_remaining! - b.minutes_remaining!)[0]
  const Icon = typeMeta[node.type].icon
  const severity = snapshot.incidents.find(i => i.failed_node === node.id)?.severity ?? 'Low' // computed by the backend
  return (
    <button onClick={() => select(node.id)} className={`w-full rounded-md border p-3 text-left transition-colors ${selectedId === node.id ? 'border-accent bg-raised' : 'border-line bg-raised/50 hover:border-muted/50'}`}>
      <div className="flex items-center gap-2.5">
        <span className="grid size-8 shrink-0 place-items-center rounded-md bg-down/12 text-down"><Icon size={17} /></span>
        <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{node.name}</span><span className="text-xs text-muted">{typeMeta[node.type].label}, {incident.recovery_status === 'UNDER_REPAIR' ? 'under repair' : 'offline'}</span></span>
        <span className="rounded-full bg-down/12 px-2 py-0.5 text-[11px] font-medium text-down">{severity}</span>
      </div>
      <dl className="mt-3 text-xs">
        <div><dt className="text-muted">Affected infrastructure</dt>
          <dd className="mt-1 flex flex-wrap gap-1">{affected.length ? affected.map(a => {
            const t = tones[toneOf(a)]
            return <span key={a.node_id} title={t.label} className={`rounded px-1.5 py-0.5 ${t.bg} ${t.text}`}>{nodeById[a.node_id].name}</span>
          }) : <span>No dependents predicted to fail</span>}</dd>
        </div>
      </dl>
      {next ? <dl className="mt-2 flex items-end justify-between gap-2 border-t border-line pt-2 text-xs">
        <div><dt className="text-muted">Predicted next failure</dt><dd className="mt-0.5">{nodeById[next.node_id].name}</dd></div>
        <div className="text-right"><dt className="text-muted">Time until failure</dt><dd className={`mt-0.5 font-mono text-sm ${tones[toneOf(next)].text}`}>{duration(next.minutes_remaining!)}</dd></div>
      </dl> : <p className="mt-2 border-t border-line pt-2 text-xs text-muted">No further failures pending from this incident</p>}
    </button>
  )
}
