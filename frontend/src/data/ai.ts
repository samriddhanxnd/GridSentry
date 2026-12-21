/** Client for the backend AI endpoints. The browser never talks to AWS. */
import { post, request } from './source'
import type { ResponseMode } from '../types'

export type AiSource = 'bedrock' | 'fallback'
interface Meta { source: AiSource; notice: string | null }
export interface Explanation {
  what_failed: string; why: string; affected: string; next: string
  time_available: string; most_critical: string; actions: string[]
}
export type IncidentAnalysis = Meta & { explanation: Explanation }
export type Briefing = Meta & { briefing: string }
export type ChatAnswer = Meta & { answer: string; time: string }
export type ChatTurn = { role: 'user' | 'assistant'; text: string }

export const getAiStatus = () => request<{ configured: boolean; model: string | null }>('/ai/status')
export const explainIncident = (node_id: string, at: number, mode: ResponseMode) =>
  post<IncidentAnalysis>('/ai/incident', { node_id, at, mode })
export const crewBriefing = (node_id: string, at: number, mode: ResponseMode) =>
  post<Briefing>('/ai/briefing', { node_id, at, mode })
export const askGridSentry = (question: string, history: ChatTurn[], at: number, mode: ResponseMode) =>
  post<ChatAnswer>('/ai/chat', { question, history, at, mode })
