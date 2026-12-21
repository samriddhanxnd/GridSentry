import { History, LayoutDashboard, Network, Settings, Truck, Zap } from 'lucide-react'
import { useApp, type Page } from '../../state'

const items: { id: Page; label: string; icon: typeof Zap }[] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'network', label: 'Infrastructure Network', icon: Network },
  { id: 'simulation', label: 'Failure Simulation', icon: Zap },
  { id: 'crews', label: 'Crew Dispatcher', icon: Truck },
  { id: 'history', label: 'Incident History', icon: History },
  { id: 'settings', label: 'Settings', icon: Settings },
]

export function Sidebar() {
  const { page, go } = useApp()
  return (
    <nav aria-label="Main" className="flex gap-1 overflow-x-auto border-b border-line bg-panel/60 p-2 md:w-16 md:flex-col md:border-b-0 md:border-r md:py-4 xl:w-60">
      {items.map(({ id, label, icon: Icon }) => (
        <button key={id} onClick={() => go(id)} title={label} aria-label={label} aria-current={page === id ? 'page' : undefined}
          className={`flex shrink-0 items-center gap-3 rounded-md px-3 py-2.5 text-left text-sm transition-colors ${page === id ? 'bg-raised text-ink shadow-[inset_2px_0_0_var(--color-accent)]' : 'text-muted hover:bg-raised/60 hover:text-ink'}`}>
          <Icon size={18} className={page === id ? 'text-accent' : ''} />
          <span className="hidden xl:inline">{label}</span>
        </button>
      ))}
    </nav>
  )
}
