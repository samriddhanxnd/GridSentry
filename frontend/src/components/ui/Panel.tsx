import type { ReactNode } from 'react'

export function Panel({ title, aside, children, className = '' }: { title: string; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`min-w-0 rounded-lg border border-line bg-panel shadow-[0_8px_24px_-16px_#000] ${className}`}>
      <header className="flex min-h-11 flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2">
        <h2 className="text-sm font-semibold [font-stretch:112%]">{title}</h2>
        {aside && <div className="text-xs text-muted">{aside}</div>}
      </header>
      <div className="p-4">{children}</div>
    </section>
  )
}
