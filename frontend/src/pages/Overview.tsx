import { IncidentAnalysis } from '../components/ai/IncidentAnalysis'
import { CascadeForecast, HealthDistribution, IncidentsOverTime, RecoveryProgress } from '../components/charts/Charts'
import { CrewPanel } from '../components/dashboard/CrewPanel'
import { IncidentPanel } from '../components/dashboard/IncidentPanel'
import { CascadeTimeline } from '../components/dashboard/CascadeTimeline'
import { KpiStrip } from '../components/dashboard/KpiStrip'
import { MetricGrid } from '../components/dashboard/MetricGrid'
import { Timeline } from '../components/dashboard/Timeline'
import { DependencyGraph } from '../components/graph/DependencyGraph'

export function Overview() {
  return <>
    <KpiStrip />
    <Timeline />
    <DependencyGraph />
    <div className="grid gap-4 xl:grid-cols-2"><CascadeTimeline /><IncidentPanel /></div>
    <IncidentAnalysis />
    <MetricGrid />
    <CrewPanel />
    <div className="grid gap-4 lg:grid-cols-2">
      <HealthDistribution /><IncidentsOverTime /><CascadeForecast /><RecoveryProgress />
    </div>
  </>
}
