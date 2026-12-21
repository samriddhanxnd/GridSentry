import { WifiOff } from 'lucide-react'
import { useApp } from '../../state'

export function OfflineBanner() {
  const { online, retryNow } = useApp()
  if (online) return null
  return (
    <div role="alert" data-testid="offline-banner" className="flex flex-wrap items-center gap-3 border-b border-down bg-down/12 px-4 py-2 text-sm text-down">
      <WifiOff size={16} className="shrink-0" />
      <p className="min-w-0 flex-1">The backend is not reachable. You are looking at the last known state, and changes cannot be saved. Retrying automatically.</p>
      <button onClick={retryNow} className="rounded-md border border-down/50 px-3 py-1 text-xs">Retry now</button>
    </div>
  )
}
