import { CrewPanel } from '../components/dashboard/CrewPanel'
import { RepairTargetCard } from '../components/dashboard/RepairTargetCard'
import { Timeline } from '../components/dashboard/Timeline'
import { WeightsPanel } from '../components/dashboard/WeightsPanel'
import { Panel } from '../components/ui/Panel'
import { useApp } from '../state'

export function Crews() {
  const { scenario, dispatch: { targets } } = useApp()
  return <>
    <Timeline />
    <Panel title="Recommended repair order" aside={scenario?.name ?? 'Custom simulation'}>
      {targets.length ? <ol className="space-y-3">{targets.map(t => <RepairTargetCard key={t.node_id} target={t} />)}</ol>
        : <p className="py-6 text-center text-sm text-muted">Nothing needs repair at this point. Simulate a failure, run a scenario, or move the timeline.</p>}
    </Panel>
    <CrewPanel />
    <WeightsPanel />
  </>
}
