import { BatteryCharging, RotateCcw, X, Zap } from 'lucide-react'
import { clockLabel, duration, toneOf, tones, typeMeta } from '../../lib'
import { useApp } from '../../state'

export function NodePanel({ id }: { id: string }) {
  const { nodeById, topology, snapshot, select, failNode, restoreNode, restoreBackup, busy, clock, history } = useApp()
  const node = nodeById[id]
  const events = snapshot.events
  const byId = Object.fromEntries(snapshot.nodes.map(n => [n.node_id, n]))
  const p = byId[id], t = tones[toneOf(p)]
  const earlier = (history?.entries ?? []).filter(e => e.node_id === id && e.run < history!.run)
  const dependents = topology.edges.filter(e => e.source === id)
  const direct = p.origin === 'direct' && p.status === 'FAILED'
  const root = p.origin === 'cascade' ? p.cause_chain[0] : null

  const link = (nid: string, note: string) => {
    const tone = tones[toneOf(byId[nid])]
    return (
      <button key={nid + note} onClick={() => select(nid)} className="flex w-full items-center gap-2 rounded-md border border-line bg-panel/70 px-2 py-1.5 text-left hover:border-accent">
        <span className="size-2 shrink-0 rounded-full" style={{ background: tone.hex }} title={tone.label} />
        <span className="min-w-0 flex-1"><span className="block truncate">{nodeById[nid].name}</span><span className="block text-[10px] text-muted">{note}, {tone.label.toLowerCase()}</span></span>
      </button>
    )
  }
  const h = 'mb-1.5 mt-5 text-xs font-semibold'
  const btn = 'flex flex-1 items-center justify-center gap-1.5 rounded-md px-2 py-2 text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-35'
  return (
    <aside aria-label={`${node.name} details`} className="absolute inset-x-2 bottom-2 top-1/3 z-10 flex flex-col rounded-lg border border-line bg-raised/95 text-xs shadow-2xl backdrop-blur sm:left-auto sm:top-2 sm:w-72">
      <div className="flex items-start justify-between gap-2 border-b border-line p-3">
        <div><h3 className="text-sm font-semibold">{node.name}</h3><p className="text-muted">{typeMeta[node.type].label}, {node.location}</p></div>
        <button aria-label="Close details" onClick={() => select(null)} className="rounded p-1 hover:bg-panel"><X size={16} /></button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        <p className={`inline-block rounded-full px-2 py-0.5 font-medium ${t.bg} ${t.text}`}>{t.label}{p.status === 'AT_RISK' && `, fails in ${duration(p.minutes_remaining!)}`}</p>
        <dl className="mt-3 grid grid-cols-2 gap-y-1.5">
          {([['ID', node.id], ['Health', `${p.health}%`], ['Criticality', `${node.criticality}/10`], ['Risk score', `${p.risk_score}/100 ${p.risk_level}`], ['Impact score', `${node.impact_score}/100`], ['Population served', node.population_served.toLocaleString('en-IN')], ['Repair time', duration(node.repair_min)]] as const).map(([k, v]) => (
            <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className="text-right font-mono">{v}</dd></div>
          ))}
        </dl>
        {p.cause_chain.length > 1 && <><h4 className={h}>Failure path</h4><p className="leading-relaxed">{p.cause_chain.map(x => nodeById[x].name).join(', then ')}</p></>}
        <h4 className={h}>Estimated backup duration</h4>
        {node.requires.length ? <ul className="space-y-1">{node.requires.map(r => <li key={r.resource} className="flex justify-between"><span className="capitalize text-muted">{r.resource}</span><span className="font-mono">{duration(r.buffer_min)}</span></li>)}</ul>
          : <p className="text-muted">Primary source with no upstream dependencies.</p>}
        <h4 className={h}>Depends on</h4>
        {node.requires.length ? <div className="space-y-1">{node.requires.flatMap(r => r.providers.map(pid => link(pid, `${r.resource}${r.providers.length > 1 ? ' (redundant)' : ''}`)))}</div> : <p className="text-muted">Nothing</p>}
        <h4 className={h}>Dependent nodes</h4>
        {dependents.length ? <div className="space-y-1">{dependents.map(e => link(e.target, e.resource))}</div> : <p className="text-muted">Nothing depends on this node</p>}
        <h4 className={h}>Failure history</h4>
        <ul className="space-y-1.5" data-testid="failure-history">
          {events.filter(e => e.node_id === id).reverse().map((e, i) => <li key={`e${i}`}><span className="font-mono text-accent">{clockLabel(e.t)}</span> {e.event}</li>)}
          {earlier.map(e => <li key={e.id}><span className="text-muted">Earlier run {e.run}, {clockLabel(e.failed_at)}:</span> {e.status === 'restored' ? `restored at ${clockLabel(e.resolved_at!)}` : 'cleared by a reset'}</li>)}
          {!events.some(e => e.node_id === id) && !earlier.length && <li className="text-muted">No recorded failures</li>}
        </ul>
      </div>
      <div className="border-t border-line p-3">
        <div className="flex gap-2">
          <button className={`${btn} bg-down text-white hover:bg-down/85`} disabled={busy || p.status === 'FAILED'} onClick={() => failNode(id)}><Zap size={14} />Simulate Failure</button>
          <button className={`${btn} bg-ok text-canvas hover:bg-ok/85`} disabled={busy || !direct} onClick={() => restoreNode(id)}><RotateCcw size={14} />Restore Node</button>
        </div>
        {p.status === 'AT_RISK' && p.origin === 'cascade' && (
          <button className={`${btn} mt-2 w-full border border-line hover:border-accent`} disabled={busy} onClick={() => restoreBackup(id, p.minutes_remaining! + 120)}><BatteryCharging size={14} />Restore backup (+2 h)</button>
        )}
        {root ? <p className="mt-2 text-muted">This node is affected by an upstream failure. <button className="text-accent underline" onClick={() => select(root)}>Open {nodeById[root].name}</button> to restore it.</p>
          : <p className="mt-2 text-muted">Actions apply at {clockLabel(clock)} on the timeline.</p>}
      </div>
    </aside>
  )
}
