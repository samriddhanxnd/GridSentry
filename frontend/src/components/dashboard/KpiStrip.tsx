import { Activity, CheckCheck, Hourglass, ShieldAlert, Siren, Wrench } from 'lucide-react'
import type { ReactNode } from 'react'
import { duration, tones } from '../../lib'
import { useApp } from '../../state'
import { computeKpis } from './kpis'

function Kpi({ id, label, value, unit, detail, color, icon: Icon, meter, help }: {
  id: string; label: string; value: ReactNode; unit?: string; detail: ReactNode; color: string; icon: typeof Activity; meter?: number; help: string
}) {
  return (
    <div data-testid={`kpi-${id}`} title={help} className="relative overflow-hidden rounded-lg border border-line bg-panel p-3.5 shadow-(--shadow-panel)">
      <div className="flex items-start justify-between gap-2"><span className="label">{label}</span><Icon size={16} style={{ color }} aria-hidden /></div>
      <div className="mt-1.5 flex items-baseline gap-1">
        <span data-testid="kpi-value" className="num text-[28px] leading-none font-semibold" style={{ color }}>{value}</span>
        {unit && <span className="text-sm text-muted">{unit}</span>}
      </div>
      <div className="mt-1.5 min-h-8 text-xs leading-snug text-muted">{detail}</div>
      {meter !== undefined && <div className="absolute inset-x-0 bottom-0 h-1 bg-raised" role="presentation"><div className="bar-fill h-full" style={{ width: `${Math.min(100, Math.max(0, meter))}%`, background: color }} /></div>}
    </div>
  )
}

/** Six numbers an operator needs at a glance, all derived from the backend's current frame. */
export function KpiStrip() {
  const { snapshot, topology, dispatch, timeline, nodeById } = useApp()
  const k = computeKpis(snapshot, topology.nodes, dispatch, timeline?.entries ?? [])
  const health = k.health >= 90 ? tones.ok.hex : k.health >= 70 ? tones.watch.hex : k.health >= 50 ? tones.imminent.hex : tones.down.hex
  const exposure = k.exposure === 0 ? tones.ok.hex : k.exposure < 25 ? tones.watch.hex : k.exposure < 50 ? tones.imminent.hex : tones.down.hex
  return (
    <section aria-label="Key indicators" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      <Kpi id="health" label="City health score" value={k.health} unit="/ 100" color={health} icon={Activity} meter={k.health}
        help="Criticality-weighted share of infrastructure still working, from the simulation engine."
        detail={k.health === 100 ? 'All infrastructure working' : `${snapshot.metrics.failed} failed, ${snapshot.metrics.at_risk} at risk`} />
      <Kpi id="risk" label="Total cascading risk" value={k.exposure} unit="%" color={exposure} icon={ShieldAlert} meter={k.exposure}
        help="Share of the network, weighted by criticality, that has failed or is predicted to fail."
        detail={k.topRisk ? <>Highest: {nodeById[k.topRisk.nodeId].name}, <span className="num text-ink">{k.topRisk.score}</span></> : 'No cascade in progress'} />
      <Kpi id="critical" label="Critical facilities affected" value={k.critical.affected} unit={`of ${k.critical.total}`} icon={Siren}
        color={k.critical.affected ? tones.down.hex : tones.ok.hex} meter={k.critical.total ? 100 * k.critical.affected / k.critical.total : 0}
        help="Facilities with criticality 8 or more that are failed or at risk."
        detail={k.critical.affected ? k.critical.names.join(', ') : 'All critical facilities safe'} />
      <Kpi id="next" label="Time to next failure" value={k.next ? duration(k.next.minutes) : 'None'} icon={Hourglass}
        color={!k.next ? tones.ok.hex : k.next.minutes <= 60 ? tones.imminent.hex : tones.watch.hex}
        help="Soonest predicted failure among at-risk nodes at the selected time."
        detail={k.next ? nodeById[k.next.nodeId].name : 'No failure predicted'} />
      <Kpi id="repairs" label="Repairs in progress" value={k.repairs.inProgress} icon={Wrench} color={tones.repair.hex}
        help="Crews on site and working, from the dispatcher."
        detail={k.repairs.enRoute ? `${k.repairs.enRoute} more crew${k.repairs.enRoute > 1 ? 's' : ''} en route` : 'No crews travelling'} />
      <Kpi id="recovery" label="Recovery" value={k.recovery ? k.recovery.pct : '–'} unit={k.recovery ? '%' : undefined} icon={CheckCheck}
        color={k.recovery && k.recovery.pct === 100 ? tones.ok.hex : tones.repair.hex} meter={k.recovery?.pct}
        help="Affected nodes that are back to normal, using the engine's timeline."
        detail={k.recovery ? `${k.recovery.recovered} of ${k.recovery.affected} affected nodes recovered` : 'Nothing to recover'} />
    </section>
  )
}
