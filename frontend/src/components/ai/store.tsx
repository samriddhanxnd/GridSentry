/** Keeps AI results across page changes and tracks which simulation state each one describes. */
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import * as api from '../../data/ai'
import { useApp } from '../../state'
import type { ResponseMode } from '../../types'

interface Stamp { revision: number; at: number; mode: ResponseMode }
export type Job<T> = Stamp & { loading: boolean; result?: T; error?: string }
type Jobs<T> = Record<string, Job<T>>

function useJobs<T>(call: (nodeId: string, at: number, mode: ResponseMode) => Promise<T>) {
  const [jobs, setJobs] = useState<Jobs<T>>({})
  const latest = useRef<Record<string, number>>({})
  const run = useCallback(async (nodeId: string, stamp: Stamp) => {
    const id = latest.current[nodeId] = (latest.current[nodeId] ?? 0) + 1
    setJobs(j => ({ ...j, [nodeId]: { ...stamp, loading: true } }))
    let done: Job<T>
    try { done = { ...stamp, loading: false, result: await call(nodeId, stamp.at, stamp.mode) } }
    catch (e) { done = { ...stamp, loading: false, error: e instanceof Error ? e.message : String(e) } }
    // A newer request for the same node wins.
    if (latest.current[nodeId] === id) setJobs(j => ({ ...j, [nodeId]: done }))
  }, [call])
  return [jobs, run] as const
}

interface Message { role: 'user' | 'assistant'; text: string; answer?: api.ChatAnswer }
interface Ctx {
  analyses: Jobs<api.IncidentAnalysis>; analyse: (nodeId: string) => void
  briefings: Jobs<api.Briefing>; brief: (nodeId: string) => void
  aiStatus: { configured: boolean; model: string | null } | null
  messages: Message[]; asking: boolean; chatError: string | null
  ask: (question: string) => Promise<boolean>; clearChat: () => void
}
const Context = createContext<Ctx | null>(null)
export const useAi = () => useContext(Context)!

export function AiProvider({ children }: { children: ReactNode }) {
  const { revision, clock, mode, online } = useApp()
  const [aiStatus, setAiStatus] = useState<Ctx['aiStatus']>(null)
  useEffect(() => { if (online) api.getAiStatus().then(setAiStatus, () => setAiStatus(null)) }, [online])
  const [analyses, runAnalysis] = useJobs(api.explainIncident)
  const [briefings, runBriefing] = useJobs(api.crewBriefing)
  const [messages, setMessages] = useState<Message[]>([])
  const [asking, setAsking] = useState(false)
  const [chatError, setChatError] = useState<string | null>(null)
  const session = useRef(0)

  const analyse = useCallback((id: string) => void runAnalysis(id, { revision, at: clock, mode }), [runAnalysis, revision, clock, mode])
  const brief = useCallback((id: string) => void runBriefing(id, { revision, at: clock, mode }), [runBriefing, revision, clock, mode])
  const ask = useCallback(async (question: string) => {
    const mine = session.current
    const history = messages.slice(-6).map(({ role, text }) => ({ role, text: text.slice(0, 4000) }))
    setAsking(true); setChatError(null)
    setMessages(m => [...m, { role: 'user', text: question }])
    try {
      const answer = await api.askGridSentry(question, history, clock, mode)
      if (session.current === mine) setMessages(m => [...m, { role: 'assistant', text: answer.answer, answer }])
      return true
    } catch (e) {
      if (session.current === mine) {
        setMessages(m => m.slice(0, -1))
        setChatError(e instanceof Error ? e.message : String(e))
      }
      return false
    } finally { if (session.current === mine) setAsking(false) }
  }, [messages, clock, mode])
  const clearChat = useCallback(() => { session.current++; setMessages([]); setAsking(false); setChatError(null) }, [])

  return <Context.Provider value={{ aiStatus, analyses, analyse, briefings, brief, messages, asking, chatError, ask, clearChat }}>{children}</Context.Provider>
}
