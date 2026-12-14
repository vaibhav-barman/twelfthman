import { useSyncExternalStore } from 'react'
import type { TokenResponse } from './types'

const KEY = 'twelfthman.session'

type Listener = () => void
const listeners = new Set<Listener>()

function emit() {
  listeners.forEach((cb) => cb())
}

/** The stored session, or null when there is none or it has expired. */
export function getSession(): TokenResponse | null {
  let raw: string | null = null
  try {
    raw = sessionStorage.getItem(KEY)
  } catch {
    return null
  }
  if (!raw) return null
  try {
    const s = JSON.parse(raw) as TokenResponse
    if (!s?.access_token) return null
    const exp = Date.parse(s.expires_at)
    if (Number.isNaN(exp) || exp <= Date.now()) return null
    return s
  } catch {
    return null
  }
}

export function setSession(token: TokenResponse): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(token))
  } catch {
    // storage unavailable: the session just won't persist
  }
  emit()
}

export function clearSession(): void {
  try {
    sessionStorage.removeItem(KEY)
  } catch {
    // ignore
  }
  emit()
}

/** Subscribe to session changes (login, logout, 401). Returns an unsubscribe function. */
export function onSessionChange(cb: Listener): () => void {
  listeners.add(cb)
  return () => {
    listeners.delete(cb)
  }
}

// Snapshot is the raw string so useSyncExternalStore sees a stable value between changes.
function snapshot(): string | null {
  const s = getSession()
  return s ? s.access_token : null
}

/** React hook: the current session, re-rendering on login/logout/401. */
export function useSession(): TokenResponse | null {
  useSyncExternalStore(onSessionChange, snapshot)
  return getSession()
}
