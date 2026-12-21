import { Check, Copy, LoaderCircle, Radio } from 'lucide-react'
import { useState } from 'react'
import { useApp } from '../../state'
import { Failed, SourceNote, Stale } from './shared'
import { useAi } from './store'

export function CrewBriefing({ nodeId }: { nodeId: string }) {
  const { revision, clock, mode, playing } = useApp()
  const { briefings, brief } = useAi()
  const [copied, setCopied] = useState<string | null>(null)
  const job = briefings[nodeId]
  const text = job?.result?.briefing
  const copy = () => navigator.clipboard?.writeText(text!).then(() => setCopied(text!), () => setCopied(null))
  return (
    <div className="space-y-2 border-t border-line p-3 text-xs">
      <div className="flex flex-wrap gap-2">
        <button disabled={job?.loading} onClick={() => brief(nodeId)} className="flex items-center gap-1.5 rounded-md border border-accent/60 px-3 py-2 font-semibold text-accent hover:bg-accent/10 disabled:opacity-50">
          {job?.loading ? <LoaderCircle size={14} className="animate-spin" /> : <Radio size={14} />}
          {job?.loading ? 'Writing briefing…' : 'Generate crew briefing'}
        </button>
        {text && <button onClick={copy} className="flex items-center gap-1.5 rounded-md border border-line px-3 py-2 hover:border-accent">
          {copied === text ? <Check size={14} /> : <Copy size={14} />}{copied === text ? 'Copied' : 'Copy'}</button>}
      </div>
      {job?.error && <Failed message={job.error} onRetry={() => brief(nodeId)} />}
      {job?.result && <>
        {(job.revision !== revision || job.at !== clock || job.mode !== mode) && !playing && <Stale at={job.at} onUpdate={() => brief(nodeId)} />}
        <p data-testid="ai-briefing" className="rounded-md border-l-2 border-accent bg-panel p-3 text-sm leading-relaxed">{text}</p>
        <SourceNote source={job.result.source} notice={job.result.notice} />
      </>}
    </div>
  )
}
