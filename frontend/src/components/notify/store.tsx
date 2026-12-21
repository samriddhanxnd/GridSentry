/**
 * Turns changes between simulation frames into notifications, and tracks which alerts the operator dismissed.
 * Everything here is derived from the backend snapshot; nothing is invented on the client.
 */
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { clockLabel, duration } from '../../lib'
import { useApp } from '../../state'
import type { Snapshot } from '../../types'

export interface Note { id: number; kind: 'incident' | 'warning' | 'resolved'; text: string; nodeId: string; clock: string }
interface Ctx {
  notes: Note[]; toasts: Note[]; dismissNote: (id: number) => void; dismissAllNotes: () => void; dismissToast: (id: number) => void
  dismissedAlerts: Set<string>; dismissAlert: (key: string) => void; dismissAllAlerts: () => void
}
const Context = createContext<Ctx | null>(null)
export const useNotify = () => useContext(Context)!
export const alertKey = (a: { node_id: string; severity: string }) => `${a.node_id}:${a.severity}`

let counter = 0

export function NotifyProvider({ children }: { children: ReactNode }) {
  const { snapshot, nodeById } = useApp()
  const [notes, setNotes] = useState<Note[]>([])
  const [toasts, setToasts] = useState<Note[]>([])
  const [dismissedAlerts, setDismissed] = useState<Set<string>>(new Set())
  const prev = useRef<Snapshot | null>(null)

  useEffect(() => {
    const before = prev.current
    prev.current = snapshot
    // A dismissed alert that is no longer active is forgotten, so the same node failing again is a new alert.
    const live = new Set(snapshot.alerts.map(alertKey))
    setDismissed(d => d.size && [...d].some(k => !live.has(k)) ? new Set([...d].filter(k => live.has(k))) : d)
    if (!before) return
    const changed = snapshot.revision !== before.revision
    const forward = snapshot.at > before.at && snapshot.at - before.at <= 15 // playback; not a jump on the slider
    if (!(changed || (snapshot.revision === before.revision && forward))) return
    const was = Object.fromEntries(before.nodes.map(n => [n.node_id, n]))
    const found: (Omit<Note, 'id'> & { rank: number })[] = []
    const stamp = clockLabel(snapshot.at)
    for (const n of snapshot.nodes) {
      const old = was[n.node_id], name = nodeById[n.node_id]?.name ?? n.node_id
      if (!old) continue
      if (n.status === 'FAILED' && old.status !== 'FAILED') found.push({ rank: n.origin === 'direct' ? 0 : 1 + n.fails_at! / 1000, kind: 'incident', nodeId: n.node_id, clock: stamp, text: n.origin === 'direct' ? `${name} has failed.` : `${name} has failed after losing ${n.lost_dependency}.` })
      else if (n.status === 'AT_RISK' && old.status === 'OPERATIONAL') found.push({ rank: 10 + n.minutes_remaining! / 1000, kind: 'warning', nodeId: n.node_id, clock: stamp, text: `${name} is at risk and predicted to fail in ${duration(n.minutes_remaining!)}.` })
      else if (n.status === 'OPERATIONAL' && old.status !== 'OPERATIONAL') found.push({ rank: 20, kind: 'resolved', nodeId: n.node_id, clock: stamp, text: `${name} is back to normal.` })
    }
    if (!found.length) return
    found.sort((a, b) => a.rank - b.rank) // the cause first, then the soonest consequences
    const fresh: Note[] = found.slice(0, 6).map(({ rank: _, ...f }) => ({ ...f, id: ++counter }))
    if (found.length > 6) fresh.push({ id: ++counter, kind: 'warning', nodeId: found[6].nodeId, clock: stamp, text: `${found.length - 6} more infrastructure changes. See the notification list.` })
    setNotes(n => [...fresh.slice().reverse(), ...n].slice(0, 50))
    const loud = fresh.filter(f => f.kind !== 'resolved').slice(0, 3)
    setToasts(t => [...loud, ...t].slice(0, 4))
    for (const f of loud) setTimeout(() => setToasts(t => t.filter(x => x.id !== f.id)), 7000)
  }, [snapshot, nodeById])

  const dismissNote = useCallback((id: number) => setNotes(n => n.filter(x => x.id !== id)), [])
  const dismissToast = useCallback((id: number) => setToasts(n => n.filter(x => x.id !== id)), [])
  const dismissAlert = useCallback((key: string) => setDismissed(d => new Set(d).add(key)), [])
  return <Context.Provider value={{
    notes, toasts, dismissNote, dismissAllNotes: () => setNotes([]), dismissToast,
    dismissedAlerts, dismissAlert, dismissAllAlerts: () => setDismissed(new Set(snapshot.alerts.map(alertKey))),
  }}>{children}</Context.Provider>
}
