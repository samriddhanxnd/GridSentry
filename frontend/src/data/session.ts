/**
 * Which simulation this browser works on.
 *
 * Deployed builds give every visitor their own simulation, so one person's Reset never changes another's screen.
 * The id is random, is not a secret, and is kept in localStorage so a refresh keeps the same simulation.
 * `npm run dev` uses the shared simulation, which is what curl and the API docs see.
 * Override with VITE_STATE_SCOPE=shared or VITE_STATE_SCOPE=visitor.
 */
const KEY = 'gridsentry.session'
const VALID = /^[A-Za-z0-9_-]{8,64}$/

const scope = (import.meta.env.VITE_STATE_SCOPE as string | undefined) || (import.meta.env.PROD ? 'visitor' : 'shared')
let cached: string | null | undefined

function randomId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  const bytes = new Uint8Array(16)
  if (typeof crypto !== 'undefined' && crypto.getRandomValues) crypto.getRandomValues(bytes)
  else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256)
  return Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')
}

/** The session id to send with every request, or null when this build uses the shared simulation. */
export function sessionId(): string | null {
  if (cached !== undefined) return cached
  if (scope === 'shared') return (cached = null)
  try {
    const stored = localStorage.getItem(KEY)
    if (stored && VALID.test(stored)) return (cached = stored)
  } catch { /* storage unavailable: the id lasts until the page is closed */ }
  const id = randomId()
  try { localStorage.setItem(KEY, id) } catch { /* see above */ }
  return (cached = id)
}
