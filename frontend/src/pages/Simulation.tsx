import { Check, Play } from 'lucide-react'
import { CascadeForecast, RecoveryProgress } from '../components/charts/Charts'
import { CascadeTimeline } from '../components/dashboard/CascadeTimeline'
import { IncidentPanel } from '../components/dashboard/IncidentPanel'
import { Timeline } from '../components/dashboard/Timeline'
import { DependencyGraph } from '../components/graph/DependencyGraph'
import { useApp } from '../state'

export function Simulation() {
  const { scenario, selectScenario, setPlaying, topology, busy } = useApp()
  return <>
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {topology.scenarios.map(s => {
        const on = s.id === scenario?.id
        return <div key={s.id} className={`flex flex-col rounded-lg border p-4 ${on ? 'border-accent bg-raised' : 'border-line bg-panel'}`}>
          <h2 className="text-sm font-semibold">{s.name}</h2>
          <p className="mt-1 flex-1 text-xs text-muted">{s.description}</p>
          <div className="mt-3 flex gap-2 text-xs">
            <button onClick={() => selectScenario(s.id)} className="flex items-center gap-1.5 rounded-md border border-line px-3 py-1.5 hover:bg-raised">{on && <Check size={14} />}{on ? 'Loaded' : 'Load'}</button>
            <button disabled={busy} onClick={async () => { if (await selectScenario(s.id)) setPlaying(true) }} className="flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 font-medium text-canvas hover:bg-accent/85"><Play size={14} />Run from start</button>
          </div>
        </div>
      })}
    </div>
    <Timeline />
    <DependencyGraph />
    <div className="grid gap-4 xl:grid-cols-2"><CascadeTimeline /><IncidentPanel /></div>
    <div className="grid gap-4 lg:grid-cols-2"><CascadeForecast /><RecoveryProgress /></div>
  </>
}
