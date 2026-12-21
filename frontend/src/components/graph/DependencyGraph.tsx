import { Background, BackgroundVariant, MarkerType, Panel as FlowPanel, ReactFlow, ReactFlowProvider, useNodesState, useReactFlow, type Edge } from '@xyflow/react'
import { LayoutGrid, Maximize, Minus, Plus, Search } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { downstreamOf, tones, typeMeta, type Tone } from '../../lib'
import { useApp } from '../../state'
import type { NodeType } from '../../types'
import { edgeLook } from './edgeStyle'
import { InfraNodeCard, type InfraFlowNode, type Relation } from './InfraNodeCard'
import { defaultLayout } from './layout'
import { NodePanel } from './NodePanel'

const nodeTypes = { infra: InfraNodeCard }
const fitOptions = { padding: 0.08, duration: 400 }

function Graph({ tall }: { tall: boolean }) {
  const { topology, snapshot, nodeById, selectedId, select, positions, setPositions, settings } = useApp()
  const flow = useReactFlow<InfraFlowNode>()
  const [query, setQuery] = useState('')
  const [type, setType] = useState<NodeType | 'all'>('all')
  const [affectedOnly, setAffectedOnly] = useState(false)
  const [hovered, setHovered] = useState<string | null>(null)
  // On the full-height view the graph (and its details sheet) must fit the screen below whatever sits above it,
  // which varies with how the header and toolbar wrap.
  const frame = useRef<HTMLDivElement>(null)
  const [fitHeight, setFitHeight] = useState<number | null>(null)
  useLayoutEffect(() => {
    if (!tall) return
    const measure = () => {
      const el = frame.current
      if (el) setFitHeight(Math.max(480, Math.round(window.innerHeight - (el.getBoundingClientRect().top + window.scrollY) - 12)))
    }
    measure()
    addEventListener('resize', measure)
    const ro = new ResizeObserver(measure); ro.observe(document.body)
    return () => { removeEventListener('resize', measure); ro.disconnect() }
  }, [tall])

  const byId = useMemo(() => Object.fromEntries(snapshot.nodes.map(n => [n.node_id, n])), [snapshot])
  const visible = useMemo(() => new Set(topology.nodes
    .filter(n => (type === 'all' || n.type === type) && (!affectedOnly || byId[n.id].status !== 'OPERATIONAL'))
    .map(n => n.id)), [topology, type, affectedOnly, byId])

  // The node being looked at: the selection, else whatever is under the pointer.
  const focusId = selectedId ?? hovered
  const downstream = useMemo(() => focusId ? downstreamOf(topology.edges, focusId) : new Set<string>(), [topology.edges, focusId])
  // What the focus depends on stays visible (its cause is context), only unrelated nodes are dimmed.
  const upstream = useMemo(() => focusId ? downstreamOf(topology.edges.map(e => ({ source: e.target, target: e.source })), focusId) : new Set<string>(), [topology.edges, focusId])
  const relationOf = useCallback((id: string): Relation => !focusId ? null : id === focusId ? 'focus' : downstream.has(id) ? 'downstream' : upstream.has(id) ? 'upstream' : null, [focusId, downstream, upstream])

  const [nodes, setNodes, onNodesChange] = useNodesState<InfraFlowNode>(topology.nodes.map(n => ({
    id: n.id, type: 'infra', position: positions[n.id] ?? defaultLayout[n.id] ?? { x: 0, y: 0 },
    data: { node: n, prediction: byId[n.id], active: n.id === selectedId, relation: null, dim: false },
  })))
  // Simulation state flows into the existing nodes, so drag positions and measurements survive.
  useEffect(() => {
    setNodes(ns => ns.map(n => {
      const relation = relationOf(n.id)
      return { ...n, hidden: !visible.has(n.id), data: { ...n.data, prediction: byId[n.id], active: n.id === selectedId, relation, dim: !!focusId && !relation } }
    }))
  }, [byId, visible, selectedId, setNodes, relationOf, focusId])

  const edges = useMemo<Edge[]>(() => topology.edges.map(e => {
    const look = edgeLook(byId[e.source], byId[e.target])
    const focus = [selectedId, hovered].some(id => id === e.source || id === e.target)
    // An edge is on a dependency path when both ends are the focus or depend on it.
    const onPath = !!focusId && (((e.source === focusId || downstream.has(e.source)) && downstream.has(e.target)) || ((e.target === focusId || upstream.has(e.target)) && upstream.has(e.source)))
    const id = `${e.source}->${e.target}:${e.resource}`
    return {
      id, source: e.source, target: e.target, animated: look.animated,
      hidden: !visible.has(e.source) || !visible.has(e.target),
      className: `edge-${look.state}`,
      label: settings.showLabels && focus ? e.resource : undefined,
      style: { stroke: onPath && look.state === 'healthy' ? '#5b9dff' : look.color, color: look.color, strokeWidth: look.width + (focus || onPath ? 0.75 : 0), strokeDasharray: look.dash, opacity: focusId && !onPath ? 0.25 : 1 },
      markerEnd: { type: MarkerType.ArrowClosed, color: look.color, width: 16, height: 16, markerUnits: 'userSpaceOnUse' },
      zIndex: focus ? 1 : 0,
    }
  }), [topology, byId, visible, selectedId, hovered, settings.showLabels, focusId, downstream, upstream])

  const focusNode = useCallback((id: string) => {
    setType('all'); setAffectedOnly(false); setQuery(''); select(id)
    requestAnimationFrame(() => flow.fitView({ nodes: [{ id }], maxZoom: 1.1, duration: 500 }))
  }, [flow, select])

  // Re-frame the graph when the set of visible nodes changes because of a filter.
  useEffect(() => {
    const t = setTimeout(() => flow.fitView(fitOptions), 60)
    return () => clearTimeout(t)
  }, [type, affectedOnly, flow])

  const resetLayout = () => {
    setPositions(() => ({}))
    setNodes(ns => ns.map(n => ({ ...n, position: defaultLayout[n.id] })))
    setTimeout(() => flow.fitView(fitOptions), 60)
  }

  const q = query.trim().toLowerCase()
  const matches = q ? topology.nodes.filter(n => `${n.name} ${n.id} ${typeMeta[n.type].label} ${n.location}`.toLowerCase().includes(q)) : []
  const field = 'h-9 rounded-md border border-line bg-raised px-2.5 text-xs coarse:h-11'
  const icon = 'grid size-9 place-items-center rounded-md border border-line bg-raised hover:border-accent coarse:size-11'
  return (
    <section className="min-w-0 rounded-lg border border-line bg-panel">
      <div className="flex flex-wrap items-center gap-2 border-b border-line p-2.5">
        <h2 className="mr-1 text-sm font-semibold [font-stretch:112%]">Infrastructure dependency graph</h2>
        <div className="relative min-w-44 flex-1 sm:max-w-64">
          <label className={`${field} flex items-center gap-2`}><Search size={14} className="text-muted" />
            <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search nodes" aria-label="Search infrastructure nodes" className="w-full bg-transparent outline-none"
              onKeyDown={e => { if (e.key === 'Enter' && matches[0]) focusNode(matches[0].id); if (e.key === 'Escape') setQuery('') }} /></label>
          {q && <ul className="absolute inset-x-0 top-10 z-20 max-h-64 overflow-y-auto rounded-md border border-line bg-raised p-1 text-xs shadow-xl">
            {matches.length ? matches.map(n => <li key={n.id}><button className="w-full rounded px-2 py-1.5 text-left hover:bg-panel" onClick={() => focusNode(n.id)}>{n.name}<span className="ml-2 text-muted">{typeMeta[n.type].label}</span></button></li>)
              : <li className="px-2 py-1.5 text-muted">No nodes match “{query}”</li>}
          </ul>}
        </div>
        <select value={type} onChange={e => setType(e.target.value as NodeType | 'all')} aria-label="Filter by infrastructure type" className={field}>
          <option value="all">All types</option>
          {Object.entries(typeMeta).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
        <div role="group" aria-label="Nodes to show" className="flex h-9 items-center rounded-md border border-line p-0.5 text-xs coarse:h-11">
          {([[false, 'All nodes'], [true, 'Affected only']] as const).map(([v, label]) => (
            <button key={label} aria-pressed={affectedOnly === v} onClick={() => setAffectedOnly(v)} className={`h-full rounded px-3 ${affectedOnly === v ? 'bg-accent font-medium text-canvas' : 'text-muted hover:text-ink'}`}>{label}</button>
          ))}
        </div>
        <div className="ml-auto flex gap-1.5">
          <button className={icon} aria-label="Zoom in" title="Zoom in" onClick={() => flow.zoomIn({ duration: 250 })}><Plus size={16} /></button>
          <button className={icon} aria-label="Zoom out" title="Zoom out" onClick={() => flow.zoomOut({ duration: 250 })}><Minus size={16} /></button>
          <button className={icon} aria-label="Fit to screen" title="Fit to screen" onClick={() => flow.fitView(fitOptions)}><Maximize size={15} /></button>
          <button className={icon} aria-label="Reset layout" title="Reset layout" onClick={resetLayout}><LayoutGrid size={15} /></button>
        </div>
      </div>
      <div ref={frame} style={tall && fitHeight ? { height: fitHeight } : undefined} className={`relative ${tall ? 'min-h-[480px]' : 'h-[min(640px,75vh)] min-h-[420px]'} rounded-b-lg bg-canvas`}>
        <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={onNodesChange}
          onNodeClick={(_, n) => select(n.id)} onPaneClick={() => select(null)}
          onNodeMouseEnter={(_, n) => setHovered(n.id)} onNodeMouseLeave={() => setHovered(null)}
          onNodeDragStop={(_, __, moved) => setPositions(p => ({ ...p, ...Object.fromEntries(moved.map(n => [n.id, n.position])) }))}
          nodesConnectable={false} deleteKeyCode={null} colorMode="dark" minZoom={0.25} maxZoom={2} fitView fitViewOptions={fitOptions}>
          <Background variant={BackgroundVariant.Dots} gap={24} size={1} color="#1e3050" />
          <FlowPanel position="bottom-left" className="!m-2 flex max-w-[70%] flex-wrap gap-x-3 gap-y-1 rounded-md border border-line bg-panel/90 px-2.5 py-1.5 text-[11px] text-muted">
            {(Object.keys(tones) as Tone[]).map(t => <span key={t} className="flex items-center gap-1.5"><span className="size-2 rounded-full" style={{ background: tones[t].hex }} />{tones[t].label}</span>)}
          </FlowPanel>
        </ReactFlow>
        {visible.size === 0 && <div className="pointer-events-none absolute inset-0 grid place-content-center text-center text-sm text-muted">
          {affectedOnly ? 'No affected nodes match these filters at this time.' : 'No nodes match this filter.'}</div>}
        {selectedId && nodeById[selectedId] && <NodePanel id={selectedId} />}
      </div>
    </section>
  )
}

export function DependencyGraph({ tall = false }: { tall?: boolean }) {
  return <ReactFlowProvider><Graph tall={tall} /></ReactFlowProvider>
}
