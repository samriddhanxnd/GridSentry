/**
 * Single source of truth for the UI. All simulation logic runs in the FastAPI backend;
 * this store holds view state (clock, mode, selection) and the latest server responses.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import * as api from './data/source'
import type { Dispatch, Forecast, HistoryResponse, InfraNode, ResponseMode, ScenarioMeta, Snapshot, TimelineResponse, Topology, Weights } from './types'

export type Page = 'overview' | 'network' | 'simulation' | 'crews' | 'history' | 'settings'
const pages: Page[] = ['overview', 'network', 'simulation', 'crews', 'history', 'settings']
const readPage = (): Page => pages.find(p => `#/${p}` === location.hash) ?? 'overview'

const POLL_MS = Math.max(1000, Number(import.meta.env.VITE_POLL_MS) || 2500)
export const STEP_MIN = 5
export const MAX_MIN = 720

interface Settings { operator: string; speedMs: number; showLabels: boolean; motion: boolean }
const defaults: Settings = { operator: 'Duty Operator', speedMs: 900, showLabels: true, motion: true }
function readSettings(): Settings {
  try { return { ...defaults, ...JSON.parse(localStorage.getItem('samarium.settings') ?? '{}') } } catch { return defaults }
}

type Positions = Record<string, { x: number; y: number }>

interface Ctx {
  page: Page; go: (p: Page) => void
  topology: Topology; nodeById: Record<string, InfraNode>
  snapshot: Snapshot; dispatch: Dispatch; forecast: Forecast; busy: boolean
  /** The backend's change counter for the loaded frame. Every panel on screen was built from this one revision. */
  revision: number
  /** False while the backend cannot be reached. The last known state stays on screen. */
  online: boolean; retryNow: () => void
  history: HistoryResponse | null
  /** The engine's ordered account of the cascade; null until first loaded. */
  timeline: TimelineResponse | null
  assignCrew: (nodeId: string, crewId: string, reassign: boolean) => void
  setCrewAvailable: (crewId: string, available: boolean) => void
  setWeights: (w: Weights) => void
  scenario: ScenarioMeta | null; selectScenario: (id: string) => Promise<boolean>
  failNode: (id: string) => void; restoreNode: (id: string) => void
  restoreBackup: (id: string, minutes: number) => void; clearAll: () => void
  mode: ResponseMode; setMode: (m: ResponseMode) => void
  clock: number; setClock: (t: number) => void
  playing: boolean; setPlaying: (p: boolean) => void
  selectedId: string | null; select: (id: string | null) => void
  positions: Positions; setPositions: (update: (p: Positions) => Positions) => void
  settings: Settings; updateSettings: (s: Partial<Settings>) => void
}
const Context = createContext<Ctx | null>(null)
export const useApp = () => useContext(Context)!

const message = (e: unknown) => e instanceof Error ? e.message : String(e)

export function AppProvider({ children }: { children: ReactNode }) {
  const [page, setPage] = useState(readPage)
  const [topology, setTopology] = useState<Topology | null>(null)
  // State and dispatch view are fetched and stored together, so panels never mix two points in time.
  const [frame, setFrame] = useState<{ snapshot: Snapshot; dispatch: Dispatch } | null>(null)
  const snapshot = frame?.snapshot
  const [online, setOnline] = useState(true)
  const [history, setHistory] = useState<HistoryResponse | null>(null)
  const frameRevision = useRef(-1)
  const frameLoads = useRef(0) // counts frames received, so a change can wait for the screen to catch up
  const [timeline, setTimeline] = useState<TimelineResponse | null>(null)
  const [forecast, setForecast] = useState<Forecast | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false)
  const [version, setVersion] = useState(0) // bumped to refetch after a change or a retry
  const [mode, setMode] = useState<ResponseMode>('dispatch')
  const [clock, setClock] = useState(0)
  const [playing, setPlaying] = useState(false)
  const lastStepAt = useRef(0)
  const [selectedId, select] = useState<string | null>(null)
  const [positions, setPositions] = useState<Positions>({})
  const [settings, setSettings] = useState(readSettings)

  useEffect(() => {
    const on = () => setPage(readPage())
    addEventListener('hashchange', on)
    return () => removeEventListener('hashchange', on)
  }, [])

  useEffect(() => {
    if (topology) return
    api.getTopology().then(setTopology, e => setError(message(e)))
  }, [topology, version])

  useEffect(() => {
    const c = new AbortController()
    Promise.all([api.getState(clock, mode, c.signal), api.getDispatch(clock, mode, c.signal)]).then(([s, d]) => {
      if (c.signal.aborted) return
      // The two responses are separate requests. If the simulation changed between them, ask again.
      if (s.revision !== d.revision) { setVersion(v => v + 1); return }
      frameRevision.current = s.revision; frameLoads.current += 1
      setOnline(true); setFrame({ snapshot: s, dispatch: d })
    }, e => {
      if (c.signal.aborted) return
      setPlaying(false)
      if (e instanceof api.Unreachable && frameRef.current) setOnline(false) // keep showing the last known state
      else setError(message(e))
    })
    return () => c.abort()
  }, [clock, mode, version])

  const frameRef = useRef(frame); frameRef.current = frame
  useEffect(() => {
    const c = new AbortController()
    api.getHistory(c.signal).then(h => { if (!c.signal.aborted) setHistory(h) }, () => { /* the next change retries */ })
    return () => c.abort()
  }, [frame?.snapshot.revision])

  // Poll a cheap change counter, so changes made elsewhere (another tab, the API) show up,
  // and so an outage is noticed and recovered from without a reload.
  const wasOnline = useRef(true); wasOnline.current = online
  useEffect(() => {
    const tick = async () => {
      if (document.hidden || inFlight.current) return
      try {
        const { revision } = await api.getRevision()
        if (!wasOnline.current) setError(e => e && /Cannot reach/.test(e) ? null : e) // the outage is over; its error is stale
        if (!wasOnline.current || revision !== frameRevision.current) setVersion(v => v + 1)
        setOnline(true)
      } catch (e) { if (e instanceof api.Unreachable) setOnline(false) }
    }
    const id = setInterval(() => void tick(), POLL_MS)
    document.addEventListener('visibilitychange', tick)
    return () => { clearInterval(id); document.removeEventListener('visibilitychange', tick) }
  }, [])

  useEffect(() => {
    const c = new AbortController()
    api.getForecast(c.signal).then(setForecast, e => { if (!c.signal.aborted) setError(message(e)) })
    return () => c.abort()
  }, [version])

  useEffect(() => {
    const c = new AbortController()
    api.getTimeline(mode, c.signal).then(t => { if (!c.signal.aborted) setTimeline(t) }, () => { /* shown empty; the next change retries */ })
    return () => c.abort()
  }, [version, mode])

  // Advance only once the previous frame has arrived, so a slow backend cannot be outrun.
  const loadedAt = snapshot?.at
  useEffect(() => {
    if (!playing || loadedAt !== clock) return
    if (clock >= MAX_MIN) { setPlaying(false); return }
    // Settings promise "15 simulated minutes every speedMs", so one 5-minute step takes speedMs / 3 in total.
    // The time spent fetching the frame counts towards it, so a slow backend slows playback only when it must.
    const wait = Math.max(0, settings.speedMs / (15 / STEP_MIN) - (Date.now() - lastStepAt.current))
    const t = setTimeout(() => { lastStepAt.current = Date.now(); setClock(Math.min(MAX_MIN, clock + STEP_MIN)) }, wait)
    return () => clearTimeout(t)
  }, [playing, clock, loadedAt, settings.speedMs])

  const mutate = useCallback(async (action: () => Promise<unknown>) => {
    if (inFlight.current) return false
    inFlight.current = true; setBusy(true); setError(null)
    let ok = false
    try { await action(); ok = true }
    catch (e) { if (e instanceof api.Unreachable) setOnline(false); setError(message(e)) }
    const loads = frameLoads.current
    setVersion(v => v + 1)
    // Stay locked until the refreshed state is on screen. Releasing earlier lets a quick second click act on
    // a stale button (for example "Simulate Failure" on a node that has just failed) and show a needless 409.
    if (ok) for (let waited = 0; frameLoads.current === loads && waited < 2000; waited += 25) await new Promise(r => setTimeout(r, 25))
    inFlight.current = false; setBusy(false)
    return ok
  }, [])

  const failNode = useCallback((id: string) => { void mutate(() => api.simulateFailure(id, clock, mode)) }, [mutate, clock, mode])
  const restoreNode = useCallback((id: string) => { void mutate(() => api.simulateRestore(id, clock, mode)) }, [mutate, clock, mode])
  const restoreBackup = useCallback((id: string, minutes: number) => { void mutate(() => api.simulateRestore(id, clock, mode, minutes)) }, [mutate, clock, mode])
  const clearAll = useCallback(() => {
    setPlaying(false)
    void mutate(async () => { await api.resetSimulation(null); setClock(0) })
  }, [mutate])
  const selectScenario = useCallback((id: string) => {
    setPlaying(false)
    return mutate(async () => { await api.resetSimulation(id); setClock(0); select(null) })
  }, [mutate])
  const assignCrew = useCallback((nodeId: string, crewId: string, reassign: boolean) => {
    void mutate(() => api.assignCrew(nodeId, crewId, clock, mode, reassign))
  }, [mutate, clock, mode])
  const setCrewAvailable = useCallback((crewId: string, available: boolean) => {
    void mutate(() => api.recalculate(clock, mode, { crew_availability: { [crewId]: available } }))
  }, [mutate, clock, mode])
  const setWeights = useCallback((weights: Weights) => {
    void mutate(() => api.recalculate(clock, mode, { weights }))
  }, [mutate, clock, mode])
  const updateSettings = useCallback((patch: Partial<Settings>) => {
    setSettings(prev => {
      const next = { ...prev, ...patch }
      try { localStorage.setItem('samarium.settings', JSON.stringify(next)) } catch { /* storage unavailable */ }
      return next
    })
  }, [])
  const nodeById = useMemo(() => Object.fromEntries((topology?.nodes ?? []).map(n => [n.id, n])), [topology])

  if (!topology || !frame || !snapshot || !forecast) return error ? (
    <div role="alert" className="grid min-h-screen place-content-center gap-4 p-6 text-center">
      <p className="text-lg font-semibold">Could not load the simulation</p>
      <p className="text-sm text-muted">{error}</p>
      {import.meta.env.DEV
        ? <p className="text-sm text-muted">Start the backend: <code className="font-mono text-ink">cd backend</code>, then <code className="font-mono text-ink">uvicorn app.main:app --reload</code></p>
        : <p className="text-sm text-muted">The service may be starting up or briefly unavailable. Try again in a moment.</p>}
      <button className="mx-auto rounded-md bg-accent px-4 py-2 text-canvas" onClick={() => { setError(null); setVersion(v => v + 1) }}>Try again</button>
    </div>
  ) : <div role="status" className="grid min-h-screen place-content-center text-muted">Loading simulation…</div>

  return (
    <Context.Provider value={{
      page, go: p => { location.hash = `/${p}` }, topology, nodeById, snapshot, dispatch: frame.dispatch, revision: snapshot.revision, online, history, timeline, retryNow: () => setVersion(v => v + 1), forecast, busy, assignCrew, setCrewAvailable, setWeights,
      scenario: topology.scenarios.find(s => s.id === snapshot.scenario_id) ?? null, selectScenario,
      failNode, restoreNode, restoreBackup, clearAll,
      mode, setMode, clock, setClock, playing, setPlaying, selectedId, select,
      positions, setPositions, settings, updateSettings,
    }}>
      <div className={settings.motion ? '' : 'no-motion'}>{children}</div>
      {error && (
        <div role="alert" className="fixed bottom-20 right-4 z-50 flex max-w-sm items-start gap-3 rounded-lg border border-down bg-raised p-3 text-sm shadow-xl">
          <p className="min-w-0 flex-1">{error}</p>
          <button className="text-accent" onClick={() => { setError(null); setVersion(v => v + 1) }}>Dismiss</button>
        </div>
      )}
    </Context.Provider>
  )
}
