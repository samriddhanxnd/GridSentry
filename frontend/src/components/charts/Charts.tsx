import { Bar, BarChart, CartesianGrid, Cell, LabelList, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { clockLabel, toneOf, tones, type Tone } from '../../lib'
import { useApp } from '../../state'
import type { ForecastPoint } from '../../types'
import { Panel } from '../ui/Panel'

const axis = { stroke: '#24344f', tick: { fill: '#91a2bd', fontSize: 11 }, tickLine: false }
const tip = { contentStyle: { background: '#17243b', border: '1px solid #24344f', borderRadius: 6, fontSize: 12 }, labelStyle: { color: '#91a2bd' }, itemStyle: { color: '#e8eef8' }, cursor: { fill: '#17243b', stroke: '#3b5078' } }
const legend = { wrapperStyle: { fontSize: 11 }, formatter: (v: string) => <span style={{ color: '#91a2bd' }}>{v}</span> }
const box = 'h-56'

export function HealthDistribution() {
  const { snapshot } = useApp()
  const data = (Object.keys(tones) as Tone[]).map(t => ({ name: tones[t].label, fill: tones[t].hex, nodes: snapshot.nodes.filter(n => toneOf(n) === t).length }))
  return (
    <Panel title="Infrastructure health distribution" aside="Nodes by status, now"><div className={box}>
      <ResponsiveContainer><BarChart data={data} layout="vertical" margin={{ right: 28 }}>
        <XAxis type="number" hide allowDecimals={false} />
        <YAxis type="category" dataKey="name" width={118} {...axis} axisLine={false} />
        <Tooltip {...tip} />
        <Bar dataKey="nodes" name="Nodes" barSize={18} radius={[0, 4, 4, 0]} isAnimationActive={false}>
          {data.map(d => <Cell key={d.name} fill={d.fill} />)}
          <LabelList dataKey="nodes" position="right" fill="#e8eef8" fontSize={12} />
        </Bar>
      </BarChart></ResponsiveContainer>
    </div></Panel>
  )
}

export function IncidentsOverTime() {
  const { history } = useApp()
  const entries = (history?.entries ?? []).filter(e => e.run === history!.run)
  const buckets = Array.from({ length: 6 }, (_, i) => ({ name: `${i * 2}-${i * 2 + 2}h`, incidents: entries.filter(e => Math.min(5, Math.floor(e.failed_at / 120)) === i).length }))
  return (
    <Panel title="Incidents over time" aside="Failures by simulated time, this run"><div className={box}>
      <ResponsiveContainer><BarChart data={buckets} margin={{ left: -28 }}>
        <CartesianGrid stroke="#1d2b45" vertical={false} />
        <XAxis dataKey="name" {...axis} /><YAxis allowDecimals={false} {...axis} axisLine={false} />
        <Tooltip {...tip} />
        <Bar dataKey="incidents" name="Incidents" fill="#3987e5" barSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
      </BarChart></ResponsiveContainer>
    </div></Panel>
  )
}

function CompareChart({ title, aside, field, unit }: { title: string; aside: string; field: 'failed' | 'health_pct'; unit: string }) {
  const { forecast, clock } = useApp()
  const value = (p: ForecastPoint) => p[field]
  const data = forecast.none.map((p, i) => ({ t: p.t, none: value(p), dispatch: value(forecast.dispatch[i]) }))
  return (
    <Panel title={title} aside={aside}><div className={box}>
      <ResponsiveContainer><LineChart data={data} margin={{ left: -20, right: 14, top: 6 }}>
        <CartesianGrid stroke="#1d2b45" vertical={false} />
        <XAxis dataKey="t" type="number" domain={[0, 720]} ticks={[0, 180, 360, 540, 720]} tickFormatter={v => `${v / 60}h`} {...axis} />
        <YAxis allowDecimals={false} domain={unit ? [0, 100] : [0, 'auto']} tickFormatter={v => `${v}${unit}`} {...axis} axisLine={false} />
        <Tooltip {...tip} labelFormatter={v => clockLabel(Number(v))} formatter={v => `${v}${unit}`} />
        <Legend {...legend} />
        <ReferenceLine x={clock} stroke="#91a2bd" strokeDasharray="3 3" />
        <Line dataKey="none" name="Manual dispatch" type="stepAfter" stroke="#d95926" strokeWidth={2} dot={false} isAnimationActive={false} />
        <Line dataKey="dispatch" name="Auto-dispatch" type="stepAfter" stroke="#3987e5" strokeWidth={2} dot={false} isAnimationActive={false} />
      </LineChart></ResponsiveContainer>
    </div></Panel>
  )
}

export const CascadeForecast = () => <CompareChart title="Predicted cascading failures" aside="Failed nodes over 12 h" field="failed" unit="" />
export const RecoveryProgress = () => <CompareChart title="Recovery progress" aside="Weighted health over 12 h" field="health_pct" unit="%" />
