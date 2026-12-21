import { CircleCheck } from 'lucide-react'
import { useApp } from '../../state'
import { Panel } from '../ui/Panel'
import { IncidentCard } from './IncidentCard'

export function IncidentPanel() {
  const list = useApp().snapshot.nodes.filter(n => n.origin === 'direct')
  return (
    <Panel title="Current incidents" aside={`${list.length} active`}>
      {list.length ? <div className="space-y-3">{list.map(i => <IncidentCard key={i.node_id} incident={i} />)}</div>
        : <div className="grid place-items-center gap-2 py-10 text-center text-sm text-muted"><CircleCheck className="text-ok" />All incidents are resolved at this time. Drag the timeline back to replay them.</div>}
    </Panel>
  )
}
