import { useApp } from '../../state'
import { Panel } from '../ui/Panel'
import { CrewCard } from './CrewCard'
import { crewStates } from './crewState'

export function CrewPanel() {
  const app = useApp()
  return (
    <Panel title="Repair crews" aside={`${app.dispatch.crews.filter(c => c.availability === 'available').length} of ${app.dispatch.crews.length} free`}>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{crewStates(app).map(s => <CrewCard key={s.crew.id} state={s} />)}</div>
    </Panel>
  )
}
