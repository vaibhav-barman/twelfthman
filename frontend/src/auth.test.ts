import { beforeEach, describe, expect, it, vi } from 'vitest'
import { clearSession, getSession, onSessionChange, setSession } from './auth'
import type { TokenResponse } from './types'

const FUTURE = new Date(Date.now() + 3600_000).toISOString()
const PAST = new Date(Date.now() - 1000).toISOString()

function token(over: Partial<TokenResponse> = {}): TokenResponse {
  return {
    access_token: 'tok',
    token_type: 'bearer',
    expires_at: FUTURE,
    user_id: 'usr_901',
    role: 'user',
    ...over,
  }
}

beforeEach(() => {
  sessionStorage.clear()
})

describe('auth session', () => {
  it('stores the session in sessionStorage only', () => {
    setSession(token())
    expect(getSession()?.access_token).toBe('tok')
    expect(sessionStorage.getItem('twelfthman.session')).toContain('tok')
    expect(globalThis.localStorage?.getItem('twelfthman.session') ?? null).toBeNull()
  })

  it('treats an expired stored session as no session', () => {
    sessionStorage.setItem('twelfthman.session', JSON.stringify(token({ expires_at: PAST })))
    expect(getSession()).toBeNull()
  })

  it('ignores corrupt storage', () => {
    sessionStorage.setItem('twelfthman.session', '{nope')
    expect(getSession()).toBeNull()
  })

  it('notifies listeners on set and clear, and supports unsubscribe', () => {
    const cb = vi.fn()
    const off = onSessionChange(cb)
    setSession(token())
    clearSession()
    expect(cb).toHaveBeenCalledTimes(2)
    expect(getSession()).toBeNull()
    off()
    setSession(token())
    expect(cb).toHaveBeenCalledTimes(2)
  })
})
