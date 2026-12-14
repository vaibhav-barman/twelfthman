import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, login, streamChat } from './api'
import { getSession, onSessionChange, setSession } from './auth'

const fetchMock = vi.fn()
const FUTURE = new Date(Date.now() + 3600_000).toISOString()

function json(data: unknown, status = 200): Response {
  return { ok: status < 300, status, body: null, json: async () => data } as unknown as Response
}

function seed() {
  setSession({
    access_token: 'tok-1',
    token_type: 'bearer',
    expires_at: FUTURE,
    user_id: 'usr_901',
    role: 'user',
  })
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  sessionStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

describe('api auth', () => {
  it('attaches the bearer token to requests', async () => {
    seed()
    fetchMock.mockResolvedValue(json({}))
    await api.getState()
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer tok-1')
  })

  it('sends no Authorization header without a session', async () => {
    fetchMock.mockResolvedValue(json({}))
    await api.getState()
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBeUndefined()
  })

  it('attaches the bearer token to the streamChat fetch', async () => {
    seed()
    fetchMock.mockResolvedValue(json({}, 500))
    await streamChat({ message: 'hi' }, () => {}).catch(() => {})
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer tok-1')
  })

  it('clears the session and fires the callback on 401', async () => {
    seed()
    const cb = vi.fn()
    onSessionChange(cb)
    fetchMock.mockResolvedValue(json({ detail: 'expired' }, 401))
    await expect(api.getState()).rejects.toMatchObject({ status: 401 })
    expect(getSession()).toBeNull()
    expect(cb).toHaveBeenCalled()
  })

  it('clears the session on a 401 from the chat stream', async () => {
    seed()
    fetchMock.mockResolvedValue(json({ detail: 'expired' }, 401))
    await expect(streamChat({ message: 'hi' }, () => {})).rejects.toMatchObject({ status: 401 })
    expect(getSession()).toBeNull()
  })

  it('login stores the session', async () => {
    const tok = {
      access_token: 'new',
      token_type: 'bearer',
      expires_at: FUTURE,
      user_id: 'usr_902',
      role: 'user',
    }
    fetchMock.mockResolvedValue(json(tok))
    await login('usr_902')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/v1/auth/demo-login')
    expect(JSON.parse(init.body)).toEqual({ user_id: 'usr_902' })
    expect(getSession()?.access_token).toBe('new')
  })

  it('a login 401 does not clear an existing session', async () => {
    seed()
    fetchMock.mockResolvedValue(json({ detail: 'bad' }, 401))
    await expect(login('usr_901')).rejects.toMatchObject({ status: 401 })
    expect(getSession()?.access_token).toBe('tok-1')
  })

  it('does not send user_id in request bodies', async () => {
    seed()
    fetchMock.mockResolvedValue(json({}))
    await api.sendChat('hi')
    await api.confirmBooking('p1')
    await api.cancelBooking('p1')
    await api.approveSwap('p2')
    for (const [, init] of fetchMock.mock.calls) {
      expect(JSON.parse(init.body)).not.toHaveProperty('user_id')
    }
  })
})
