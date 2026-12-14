import { useCallback, useEffect, useRef, useState } from 'react'
import { api, isUnreachable } from '../api'
import { getSession, onSessionChange } from '../auth'
import type { AppStateResponse, LlmHealthResponse } from '../types'

export interface MatchDaySnapshot {
  state: AppStateResponse
  /** When the request that produced this snapshot was started (performance.now()). */
  requestedAt: number
}

export interface MatchDay {
  snapshot: MatchDaySnapshot | null
  health: LlmHealthResponse | null
  loading: boolean
  /** Set when the last load failed; earlier data, if any, stays in `snapshot`. */
  error: string | null
  refresh: () => Promise<void>
  /** Adopt a state returned by a write endpoint. */
  apply: (state: AppStateResponse) => void
}

export const UNREACHABLE_MESSAGE = 'Can’t reach the Twelfthman server.'

export function useMatchDay(): MatchDay {
  const [snapshot, setSnapshot] = useState<MatchDaySnapshot | null>(null)
  const [health, setHealth] = useState<LlmHealthResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  // Responses can resolve out of order; only the newest request may win.
  const latest = useRef(0)

  const apply = useCallback((state: AppStateResponse) => {
    latest.current += 1
    setSnapshot({ state, requestedAt: performance.now() })
    setError(null)
  }, [])

  const refresh = useCallback(async () => {
    latest.current += 1
    const ticket = latest.current
    if (!getSession()) {
      // Logged out: the page still renders, without live match data.
      setSnapshot(null)
      setError(null)
      setLoading(false)
      api.getLlmHealth().then(setHealth, () => setHealth(null))
      return
    }
    const requestedAt = performance.now()
    try {
      const [state, catalogue] = await Promise.all([api.getState(), api.getContests()])
      if (ticket !== latest.current) return
      setSnapshot({
        requestedAt,
        state: {
          ...state,
          contests: catalogue.contests,
          entries: catalogue.entries,
          user: { ...state.user, wallet_balance: catalogue.wallet_balance },
        },
      })
      setError(null)
    } catch (err) {
      if (ticket !== latest.current) return
      setError(
        isUnreachable(err)
          ? UNREACHABLE_MESSAGE
          : err instanceof Error
            ? err.message
            : 'Could not load match data.',
      )
    } finally {
      setLoading(false)
    }
    // Provider health only feeds a small label, so its failure is not an error state.
    api.getLlmHealth().then(setHealth, () => setHealth(null))
  }, [])

  useEffect(() => {
    void refresh()
    const onFocus = () => void refresh()
    window.addEventListener('focus', onFocus)
    const offSession = onSessionChange(() => void refresh())
    return () => {
      window.removeEventListener('focus', onFocus)
      offSession()
    }
  }, [refresh])

  return { snapshot, health, loading, error, refresh, apply }
}
