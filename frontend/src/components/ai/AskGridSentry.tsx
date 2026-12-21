import { LoaderCircle, MessageSquareText, Send, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { clockLabel } from '../../lib'
import { useApp } from '../../state'
import { useAi } from './store'

const suggestions = [
  'What happens if Substation A fails?', 'Which hospital is most at risk?', 'Why is Crew Alpha assigned first?',
  'What happens if Water Pump 4 fails?', 'Which repair will prevent the most cascading failures?',
  'How many infrastructure nodes are currently at risk?',
]

export function AskGridSentry() {
  const { clock } = useApp()
  const { messages, asking, chatError, ask, clearChat, aiStatus } = useAi()
  const configured = aiStatus ? aiStatus.configured : null
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState('')
  const log = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    if (!open) return
    input.current?.focus()
    // Escape closes the chat wherever focus is (it can end up on the page after "Clear" removes the focused button).
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open])
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight }) }, [messages, asking, open])
  const send = async (q: string) => {
    q = q.trim()
    if (!q || asking) return
    setDraft('')
    if (!await ask(q)) setDraft(q)
  }
  if (!open) return (
    <button onClick={() => setOpen(true)} className="fixed bottom-4 right-4 z-40 flex items-center gap-2 rounded-full bg-accent px-4 py-3 text-sm font-semibold text-canvas shadow-xl">
      <MessageSquareText size={18} />Ask GridSentry
    </button>
  )
  return (
    <section role="dialog" aria-label="Ask GridSentry"
      className="fixed inset-x-2 bottom-2 z-40 flex h-[min(34rem,calc(100dvh-1rem))] flex-col rounded-lg border border-line bg-panel shadow-2xl sm:left-auto sm:right-4 sm:bottom-4 sm:w-96">
      <header className="flex items-center gap-3 border-b border-line px-4 py-2.5">
        <div className="min-w-0 flex-1">
          <h2 className="text-sm font-semibold [font-stretch:112%]">Ask GridSentry</h2>
          <p className="text-[11px] text-muted">Answers use the simulation at {clockLabel(clock)}{configured === false ? '. Bedrock is off, so answers are built in.' : ''}</p>
        </div>
        {messages.length > 0 && <button onClick={clearChat} className="text-xs text-muted hover:text-ink">Clear</button>}
        <button aria-label="Close chat" onClick={() => setOpen(false)} className="rounded-md p-1.5 hover:bg-raised"><X size={16} /></button>
      </header>
      <div ref={log} aria-live="polite" className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 text-sm">
        {messages.length === 0 && <div className="space-y-2">
          {suggestions.map(s => <button key={s} onClick={() => void send(s)} className="block w-full rounded-md border border-line bg-raised/50 p-2 text-left text-xs hover:border-accent">{s}</button>)}
        </div>}
        {messages.map((m, i) => m.role === 'user'
          ? <p key={i} className="ml-8 rounded-lg rounded-br-sm bg-accent/15 p-2.5 break-words">{m.text}</p>
          : <div key={i} data-testid="chat-answer" className="mr-4 rounded-lg rounded-bl-sm bg-raised p-2.5">
              <p className="whitespace-pre-wrap break-words">{m.text}</p>
              <p className="mt-2 text-[11px] text-muted" title={m.answer?.notice ?? undefined}>{m.answer?.source === 'bedrock' ? 'Amazon Bedrock' : 'Built-in answer'}, as of {m.answer?.time}{m.answer?.notice && configured ? `. ${m.answer.notice}` : ''}</p>
            </div>)}
        {asking && <p role="status" className="flex items-center gap-2 text-xs text-muted"><LoaderCircle size={14} className="animate-spin text-accent" />Checking the simulation…</p>}
        {chatError && <p role="alert" className="rounded-md bg-down/12 p-2 text-xs text-down">{chatError} Your question is still in the box, so you can send it again.</p>}
      </div>
      <form onSubmit={e => { e.preventDefault(); void send(draft) }} className="flex gap-2 border-t border-line p-2">
        <textarea ref={input} value={draft} onChange={e => setDraft(e.target.value)} rows={2} maxLength={1000} aria-label="Your question" placeholder="Ask about failures, risk or crews"
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(draft) } }}
          className="min-w-0 flex-1 resize-none rounded-md border border-line bg-raised p-2 text-sm placeholder:text-muted" />
        <button type="submit" aria-label="Send" disabled={!draft.trim() || asking} className="rounded-md bg-accent px-3 text-canvas disabled:opacity-35"><Send size={16} /></button>
      </form>
    </section>
  )
}
