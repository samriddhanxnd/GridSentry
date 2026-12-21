import { CircleAlert, CircleCheck, X, Zap } from 'lucide-react'
import { useApp } from '../../state'
import { useNotify } from './store'

export function Toasts() {
  const { toasts, dismissToast } = useNotify()
  const { select, go } = useApp()
  return (
    <div aria-live="polite" className="pointer-events-none fixed right-4 top-16 z-50 flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-2">
      {toasts.map(t => {
        const Icon = t.kind === 'incident' ? Zap : t.kind === 'warning' ? CircleAlert : CircleCheck
        const tone = t.kind === 'incident' ? 'border-down text-down' : t.kind === 'warning' ? 'border-watch text-watch' : 'border-ok text-ok'
        return (
          <div key={t.id} data-testid="toast" role="status" className={`toast-in pointer-events-auto relative flex items-start gap-2.5 overflow-hidden rounded-lg border border-l-4 bg-raised p-3 text-sm shadow-xl ${tone}`}>
            <Icon size={16} className="mt-0.5 shrink-0" />
            <button className="min-w-0 flex-1 text-left text-ink" onClick={() => { select(t.nodeId); go('network'); dismissToast(t.id) }}>
              {t.text}<span className="mt-0.5 block font-mono text-[11px] text-muted">{t.clock}</span></button>
            <button aria-label="Dismiss notification" onClick={() => dismissToast(t.id)} className="rounded p-0.5 text-muted hover:text-ink"><X size={14} /></button>
            <span className="toast-timer absolute inset-x-0 bottom-0 h-0.5 bg-current opacity-40" aria-hidden />
          </div>
        )
      })}
    </div>
  )
}
