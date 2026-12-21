import { RefreshCw } from 'lucide-react'
import { clockLabel } from '../../lib'
import type { AiSource } from '../../data/ai'

export function SourceNote({ source, notice }: { source: AiSource; notice: string | null }) {
  return (
    <p data-testid="ai-source" className="text-[11px] text-muted">
      {source === 'bedrock'
        ? 'Written by Amazon Bedrock from simulation data. Check against the dashboard before acting.'
        : <>Built-in summary, generated without AI. {notice}</>}
    </p>
  )
}

export function Stale({ at, onUpdate }: { at: number; onUpdate: () => void }) {
  return (
    <div data-testid="ai-stale" className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-imminent/12 p-2 text-xs text-imminent">
      <span>This describes the simulation at {clockLabel(at)}, which has since changed.</span>
      <button onClick={onUpdate} className="flex items-center gap-1.5 rounded-md border border-imminent/50 px-2 py-1"><RefreshCw size={12} />Update</button>
    </div>
  )
}

export function Failed({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-down/12 p-2 text-xs text-down">
      <span>{message}</span>
      <button onClick={onRetry} className="rounded-md border border-down/50 px-2 py-1">Try again</button>
    </div>
  )
}
