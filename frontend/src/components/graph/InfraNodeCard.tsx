import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import { useEffect, useRef, useState } from 'react'
import { duration, toneOf, tones, typeMeta } from '../../lib'
import type { InfraNode, NodePrediction } from '../../types'

/** How this node relates to the node the operator is looking at. */
export type Relation = 'focus' | 'downstream' | 'upstream' | null
export type InfraFlowNode = Node<{ node: InfraNode; prediction: NodePrediction; active: boolean; relation: Relation; dim: boolean }, 'infra'>

export function InfraNodeCard({ data }: NodeProps<InfraFlowNode>) {
  const { node, prediction: p, active, relation, dim } = data
  const tone = toneOf(p), t = tones[tone], Icon = typeMeta[node.type].icon
  // Flash once when a node turns red, but not for a node that was already red when it appeared.
  const before = useRef(tone)
  const [flash, setFlash] = useState(false)
  useEffect(() => {
    if (before.current !== 'down' && tone === 'down') { setFlash(true); const id = setTimeout(() => setFlash(false), 1200); before.current = tone; return () => clearTimeout(id) }
    before.current = tone
  }, [tone])

  const backup = node.requires.length ? `Backup ${duration(Math.min(...node.requires.map(r => r.buffer_min)))}` : 'Primary source'
  const handle = '!size-2 !border-0 !bg-[#4a6190]'
  const ring = active ? '0 0 0 3px #e8eef8, ' : relation === 'downstream' ? '0 0 0 2px #5b9dff99, ' : ''
  const glow = tone === 'ok' ? '0 8px 20px -12px #000' : `0 0 22px ${t.hex}40`
  const wash = tone === 'down' ? '#f75d6414' : tone === 'imminent' ? '#fb8b3210' : tone === 'repair' ? '#4c8dff12' : 'transparent'
  return (
    <div data-testid={`node-${node.id}`} data-tone={tone} data-relation={relation ?? undefined}
      className={`infra-node w-[240px] cursor-pointer rounded-lg border-2 bg-panel p-3 text-ink ${tone === 'imminent' ? 'node-critical' : ''} ${flash ? 'node-failed-now' : ''}`}
      style={{ borderColor: t.hex, boxShadow: `${ring}${glow}`, opacity: dim ? 0.38 : 1, backgroundImage: `linear-gradient(${wash}, ${wash})` }}>
      {node.requires.length > 0 && <Handle type="target" position={Position.Left} className={handle} />}
      <div className="flex items-center gap-2.5">
        <span className={`grid size-10 shrink-0 place-items-center rounded-md ${t.bg} ${t.text}`}><Icon size={20} /></span>
        <div className="min-w-0">
          <p className="text-sm font-semibold leading-tight" title={node.name}>{node.name}</p>
          <p className={`mt-0.5 text-xs font-medium ${t.text}`}>{t.label}{p.status === 'AT_RISK' && `, fails in ${duration(p.minutes_remaining!)}`}</p>
        </div>
      </div>
      <div className="mt-2.5 h-1.5 overflow-hidden rounded-full bg-raised"><div className="health-fill h-full rounded-full" style={{ width: `${p.health}%`, background: t.hex }} /></div>
      <div className="mt-1.5 flex justify-between text-[11px] text-muted"><span>Health <b className="num text-ink">{p.health}%</b></span><span>{p.risk_score > 0 && p.status !== 'FAILED' ? <>Risk <b className="num text-ink">{p.risk_score}</b></> : backup}</span></div>
      {relation === 'downstream' && <span className="absolute -top-2 right-2 rounded bg-accent px-1.5 py-px text-[10px] font-semibold text-canvas">Depends on selection</span>}
      <Handle type="source" position={Position.Right} className={handle} />
    </div>
  )
}
