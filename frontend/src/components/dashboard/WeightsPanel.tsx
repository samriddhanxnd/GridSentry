import { useState } from 'react'
import { useApp } from '../../state'
import type { Weights } from '../../types'
import { Panel } from '../ui/Panel'

const labels: Record<keyof Weights, string> = {
  criticality: 'Criticality of infrastructure', urgency: 'Time before next failure', downstream: 'Downstream nodes protected',
  no_alternative: 'Lack of alternative infrastructure', repair_duration: 'Repair duration', crew_fit: 'Crew travel and specialization',
}
const defaults: Weights = { criticality: 0.3, urgency: 0.2, downstream: 0.15, no_alternative: 0.15, repair_duration: 0.1, crew_fit: 0.1 }

export function WeightsPanel() {
  const { dispatch, setWeights, busy } = useApp()
  const saved = dispatch.weights
  const [draft, setDraft] = useState<Weights | null>(null)
  const w = draft ?? saved
  const keys = Object.keys(labels) as (keyof Weights)[]
  const total = keys.reduce((s, k) => s + w[k], 0)
  const dirty = !!draft && keys.some(k => draft[k] !== saved[k])
  return (
    <Panel title="Scoring formula" aside="Weights are normalised to 100%">
      <div className="grid gap-x-8 gap-y-4 md:grid-cols-2 xl:grid-cols-3">{keys.map(k => (
        <label key={k} className="text-xs">
          <span className="flex justify-between"><span>{labels[k]}</span><span className="font-mono">{total ? Math.round(100 * w[k] / total) : 0}%</span></span>
          <input type="range" aria-label={`Weight: ${labels[k]}`} min={0} max={1} step={0.05} value={w[k]} onChange={e => setDraft({ ...w, [k]: +e.target.value })} className="mt-2 w-full accent-[#5b9dff]" />
        </label>
      ))}</div>
      <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
        <button disabled={!dirty || !total || busy} onClick={() => { setWeights(w); setDraft(null) }} className="rounded-md bg-accent px-3 py-2 font-semibold text-canvas disabled:cursor-not-allowed disabled:opacity-35">Recalculate rankings</button>
        <button disabled={busy} onClick={() => { setWeights(defaults); setDraft(null) }} className="rounded-md border border-line px-3 py-2 hover:border-accent">Reset to defaults</button>
        {!total && <span className="text-imminent">At least one weight must be above 0.</span>}
      </div>
    </Panel>
  )
}
