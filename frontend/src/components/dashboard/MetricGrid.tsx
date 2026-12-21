import { CircleAlert, CircleCheck, CircleX, Network, Truck } from 'lucide-react'
import { duration, tones } from '../../lib'
import { useApp } from '../../state'
import { MetricCard } from './MetricCard'
import { crewStates } from './crewState'

export function MetricGrid() {
  const app = useApp()
  const m = app.snapshot.metrics
  const active = crewStates(app).filter(c => c.busy).length
  const next = app.snapshot.nodes.filter(n => n.status === 'AT_RISK').sort((a, b) => a.minutes_remaining! - b.minutes_remaining!)[0]
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5">
      <MetricCard label="Total infrastructure nodes" value={app.topology.nodes.length} detail={`${app.topology.edges.length} dependency links`} icon={Network} color="#5b9dff" />
      <MetricCard label="Operational nodes" value={m.operational} detail={`${m.health_pct}% weighted health`} icon={CircleCheck} color={tones.ok.hex} />
      <MetricCard label="At-risk nodes" value={m.at_risk} detail={next ? `Next failure in ${duration(next.minutes_remaining!)}` : 'No failures predicted'} icon={CircleAlert} color={tones.imminent.hex} />
      <MetricCard label="Failed nodes" value={m.failed} detail={m.failed ? `${m.population_at_failed_nodes.toLocaleString('en-IN')} population exposure` : 'No service loss'} icon={CircleX} color={tones.down.hex} />
      <MetricCard label="Active repair crews" value={active} detail={`${app.topology.crews.length - active} of ${app.topology.crews.length} available`} icon={Truck} color="#5b9dff" />
    </div>
  )
}
