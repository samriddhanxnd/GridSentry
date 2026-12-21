import type { LucideIcon } from 'lucide-react'

export function MetricCard({ label, value, detail, icon: Icon, color }: { label: string; value: number; detail: string; icon: LucideIcon; color: string }) {
  return (
    <div data-testid={`metric-${label.toLowerCase().replace(/\W+/g, '-')}`} className="rounded-lg border border-line bg-panel p-3 shadow-(--shadow-panel)" style={{ boxShadow: `inset 0 2px 0 ${color}` }}>
      <div className="flex items-start justify-between gap-2 text-xs text-muted">{label}<Icon size={17} style={{ color }} /></div>
      <div data-testid="metric-value" className="mt-1 text-2xl font-semibold [font-stretch:112%] num">{value}</div>
      <div className="mt-1 text-xs text-muted">{detail}</div>
    </div>
  )
}
