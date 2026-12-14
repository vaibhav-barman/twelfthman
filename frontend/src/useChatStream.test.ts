import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { streamChat } from './api'
import { useChatStream } from './useChatStream'

const enc = new TextEncoder()

const STEP1 = 'event: step\ndata: {"step":"ROUTING","label":"Routing"}\n\n'
const STEP2 = 'event: step\ndata: {"step":"GENERATING","label":"Writing"}\n\n'
const FINAL = 'event: final\ndata: {"answer":"hello","mode":"READ_ONLY_QA"}\n\n'

function streamResponse(chunks: string[], status = 200): Response {
  const body = new ReadableStream({
    start(c: ReadableStreamDefaultController<Uint8Array>) {
      chunks.forEach((s) => c.enqueue(enc.encode(s)))
      c.close()
    },
  })
  return { ok: status < 300, status, body, json: async () => ({}) } as unknown as Response
}

function jsonResponse(data: unknown, status = 200): Response {
  return {
    ok: status < 300,
    status,
    body: null,
    json: async () => data,
  } as unknown as Response
}

const fetchMock = vi.fn()

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  sessionStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

const REQ = { message: 'hi', user_id: 'u', session_id: 'abcdefgh' }

describe('streamChat', () => {
  it('emits steps and resolves on final (chunks split mid-frame)', async () => {
    const text = STEP1 + STEP2 + FINAL
    fetchMock.mockResolvedValue(streamResponse([text.slice(0, 20), text.slice(20, 90), text.slice(90)]))
    const steps: string[] = []
    const res = await streamChat(REQ, (e) => steps.push(e.step))
    expect(steps).toEqual(['ROUTING', 'GENERATING'])
    expect(res.answer).toBe('hello')
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/v1/chat/stream')
    expect(init.method).toBe('POST')
    expect(init.headers.Accept).toBe('text/event-stream')
    expect(JSON.parse(init.body)).toEqual(REQ)
  })

  it('rejects with the message on an error event', async () => {
    fetchMock.mockResolvedValue(
      streamResponse([STEP1, 'event: error\ndata: {"message":"boom"}\n\n']),
    )
    await expect(streamChat(REQ, () => {})).rejects.toThrow('boom')
  })

  it('rejects when the stream ends without final', async () => {
    fetchMock.mockResolvedValue(streamResponse([STEP1]))
    await expect(streamChat(REQ, () => {})).rejects.toThrow(/without a final/)
  })

  it('rejects on non-2xx', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ detail: 'nope' }, 422))
    await expect(streamChat(REQ, () => {})).rejects.toThrow('nope')
  })
})

describe('useChatStream', () => {
  it('accumulates steps, toggles loading and resolves final', async () => {
    fetchMock.mockResolvedValue(streamResponse([STEP1, STEP2, FINAL]))
    const { result } = renderHook(() => useChatStream())
    expect(result.current.loading).toBe(false)

    let promise!: Promise<unknown>
    act(() => {
      promise = result.current.send('hi')
    })
    expect(result.current.loading).toBe(true)
    let res: unknown
    await act(async () => {
      res = await promise
    })
    expect((res as { answer: string }).answer).toBe('hello')
    expect(result.current.loading).toBe(false)
    expect(result.current.steps.map((s) => s.step)).toEqual(['ROUTING', 'GENERATING'])
    expect(result.current.error).toBeNull()
    const body = JSON.parse(fetchMock.mock.calls[0][1].body)
    expect(body.session_id).toBe(result.current.sessionId)
    expect(body.user_id).toBe('usr_901')

    act(() => result.current.reset())
    expect(result.current.steps).toEqual([])
  })

  it('sets error on stream error and returns null', async () => {
    fetchMock.mockResolvedValue(streamResponse(['event: error\ndata: {"message":"bad"}\n\n']))
    const { result } = renderHook(() => useChatStream())
    let res: unknown = 'x'
    await act(async () => {
      res = await result.current.send('hi')
    })
    expect(res).toBeNull()
    await waitFor(() => expect(result.current.error).toBe('bad'))
  })

  it('persists session id across hook instances', () => {
    const a = renderHook(() => useChatStream())
    const b = renderHook(() => useChatStream())
    expect(a.result.current.sessionId).toBe(b.result.current.sessionId)
    expect(a.result.current.sessionId).toMatch(/^[A-Za-z0-9_-]{8,64}$/)
    expect(sessionStorage.getItem('twelfthman.session_id')).toBe(a.result.current.sessionId)
  })

  it('falls back to /api/v1/chat on 404', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse({ detail: 'Not Found' }, 404))
      .mockResolvedValueOnce(jsonResponse({ answer: 'fallback' }))
    const { result } = renderHook(() => useChatStream())
    let res: unknown
    await act(async () => {
      res = await result.current.send('hi')
    })
    expect((res as { answer: string }).answer).toBe('fallback')
    expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/chat')
    expect(JSON.parse(fetchMock.mock.calls[1][1].body).session_id).toBe(result.current.sessionId)
  })
})
