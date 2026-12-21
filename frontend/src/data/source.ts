/** REST client for the FastAPI backend. The only file that knows about URLs. */
import type { Dispatch, Edge, Forecast, HistoryResponse, InfraNode, ResponseMode, Snapshot, TimelineResponse, Topology, Weights } from '../types'

import { sessionId } from './session'

/** Empty in local development (the Vite proxy forwards /api). In the cloud: the API Gateway URL. */
const BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '').replace(/\/+$/, '')

/** The backend could not be reached at all (as opposed to answering with an error). */
export class Unreachable extends Error {}

/** `session` is a query parameter, not a header: a custom header would add a CORS preflight request to every GET. */
function url(path: string): string {
  const id = sessionId()
  return `${BASE}/api${path}${id ? `${path.includes('?') ? '&' : '?'}session=${encodeURIComponent(id)}` : ''}`
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(url(path), init)
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new Unreachable('Cannot reach the Samarium backend.')
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    // A dev proxy with no backend behind it answers 5xx with no JSON body.
    if (body === null && res.status >= 500) throw new Unreachable('Cannot reach the Samarium backend.')
    throw new Error(typeof body?.detail === 'string' ? body.detail : `The service returned an error (${res.status}). Try again in a moment.`)
  }
  try {
    return await res.json()
  } catch {
    // Typically VITE_API_BASE_URL was not set at build time, so /api hit the website itself and got its HTML page back.
    throw new Error('The server sent a reply this app cannot read. If you run this site, check that VITE_API_BASE_URL points at the API.')
  }
}
export const post = <T>(path: string, body: unknown) =>
  request<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

type ApiEdge = { source: string; destination: string; dependency_type: string; strength: number }
type ApiTopology = Omit<Topology, 'nodes' | 'edges'> & { nodes: Omit<InfraNode, 'requires'>[]; edges: ApiEdge[] }

export async function getTopology(): Promise<Topology> {
  const t = await request<ApiTopology>('/infrastructure')
  return {
    ...t,
    edges: t.edges.map((e): Edge => ({ source: e.source, target: e.destination, resource: e.dependency_type, strength: e.strength })),
    nodes: t.nodes.map(n => {
      const incoming = t.edges.filter(e => e.destination === n.id)
      const kinds = [...new Set(incoming.map(e => e.dependency_type))]
      return { ...n, requires: kinds.map(k => ({ resource: k, buffer_min: n.backup_duration_min[k] ?? 0, providers: incoming.filter(e => e.dependency_type === k).map(e => e.source) })) }
    }),
  }
}
export const getState = (at: number, mode: ResponseMode, signal?: AbortSignal) =>
  request<Snapshot>(`/simulation/state?at=${at}&mode=${mode}`, { signal })
export const getRevision = (signal?: AbortSignal) => request<{ revision: number }>('/simulation/revision', { signal })
export const getHistory = (signal?: AbortSignal) => request<HistoryResponse>('/incidents/history', { signal })
export const getTimeline = (mode: ResponseMode, signal?: AbortSignal) =>
  request<TimelineResponse>(`/simulation/timeline?mode=${mode}`, { signal })
export const getForecast = (signal?: AbortSignal) => request<Forecast>('/simulation/forecast', { signal })
export const simulateFailure = (node_id: string, at: number, mode: ResponseMode) =>
  post('/simulate/failure', { node_id, at, mode })
export const simulateRestore = (node_id: string, at: number, mode: ResponseMode, backup_minutes?: number) =>
  post('/simulate/restore', { node_id, at, mode, backup_minutes })
export const resetSimulation = (scenario_id: string | null) => post('/simulation/reset', { scenario_id })

export const getDispatch = (at: number, mode: ResponseMode, signal?: AbortSignal) =>
  request<Dispatch>(`/dispatcher/assignments?at=${at}&mode=${mode}`, { signal })
export const assignCrew = (node_id: string, crew_id: string, at: number, mode: ResponseMode, reassign: boolean) =>
  post<Dispatch>(`/dispatcher/${reassign ? 'reassign' : 'assign'}`, { node_id, crew_id, at, mode })
export const recalculate = (at: number, mode: ResponseMode, change: { weights?: Weights; crew_availability?: Record<string, boolean> }) =>
  post<Dispatch>('/dispatcher/recalculate', { at, mode, ...change })
