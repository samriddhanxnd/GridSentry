import { useState } from 'react'
import { IncidentAnalysis } from '../components/ai/IncidentAnalysis'
import { CascadeTimeline } from '../components/dashboard/CascadeTimeline'
import { Timeline } from '../components/dashboard/Timeline'
import { DependencyGraph } from '../components/graph/DependencyGraph'
import { Panel } from '../components/ui/Panel'
import { toneOf, tones, typeMeta } from '../lib'
import { useApp } from '../state'
import type { NodeType } from '../types'

export function Network() {
  const { topology, snapshot, select, selectedId } = useApp()
  const [type, setType] = useState<NodeType | 'all'>('all')
  const nodes = topology.nodes.filter(n => type === 'all' || n.type === type).sort((a, b) => b.impact_score - a.impact_score)
  return <>
    <Timeline />
    <DependencyGraph tall />
    <CascadeTimeline />
    <IncidentAnalysis />
    <Panel title="All infrastructure" aside={
      <label className="flex items-center gap-2">Type
        <select value={type} onChange={e => setType(e.target.value as NodeType | 'all')} className="rounded-md border border-line bg-raised px-2 py-1 text-ink coarse:py-2.5">
          <option value="all">All types</option>
          {Object.entries(typeMeta).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select></label>}>
      <div className="overflow-x-auto"><table className="w-full min-w-[640px] text-left text-sm">
        <thead className="text-xs text-muted"><tr><th className="pb-2 font-medium">Name</th><th className="font-medium">Type</th><th className="font-medium">Status</th><th className="text-right font-medium">Impact score</th><th className="text-right font-medium">Population</th></tr></thead>
        <tbody>{nodes.map(n => {
          const t = tones[toneOf(snapshot.nodes.find(p => p.node_id === n.id)!)]
          return <tr key={n.id} className={`border-t border-line ${selectedId === n.id ? 'bg-raised' : ''}`}>
            <td className="py-1"><button className="py-1 text-left hover:text-accent coarse:py-3" onClick={() => { select(n.id); scrollTo({ top: 0, behavior: 'smooth' }) }}>{n.name}</button></td>
            <td className="text-muted">{typeMeta[n.type].label}</td>
            <td><span className={`rounded-full px-2 py-0.5 text-xs ${t.bg} ${t.text}`}>{t.label}</span></td>
            <td className="text-right font-mono">{n.impact_score}</td>
            <td className="text-right font-mono">{n.population_served.toLocaleString('en-IN')}</td>
          </tr>
        })}</tbody>
      </table></div>
    </Panel>
  </>
}
