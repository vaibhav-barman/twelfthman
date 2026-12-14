import type {
  AppStateResponse,
  ApproveSwapResponse,
  BookingActionResponse,
  ChatResponse,
  ComplianceConfigResponse,
  ContestListResponse,
  LlmHealthResponse,
  MetricsResponse,
  StreamErrorEvent,
  StreamStepEvent,
  TossEventResponse,
} from './types'
import { createSseParser } from './sse'

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? ''

export const DEMO_USER_ID = 'usr_901'

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly errorCode: string | null,
    /** Server-provided explanation without the error code prefix, when there is one. */
    readonly detail: string | null,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

/** True when the backend could not be reached (network failure or a dev-proxy error). */
export function isUnreachable(err: unknown): boolean {
  if (err instanceof ApiError) return err.status >= 500 && err.detail === null
  return err instanceof TypeError
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  })

  if (!res.ok) {
    let message = `Request failed (${res.status})`
    let errorCode: string | null = null
    let detail: string | null = null
    try {
      const errBody = await res.json()
      if (typeof errBody?.detail === 'string') {
        detail = errBody.detail
        message = errBody.detail
      } else if (errBody?.detail?.message) {
        errorCode = errBody.detail.error_code ?? null
        detail = errBody.detail.message
        message = `${errorCode ?? 'ERROR'}: ${detail}`
      }
    } catch {
      // ignore json parse failure
    }
    throw new ApiError(message, res.status, errorCode, detail)
  }

  return res.json() as Promise<T>
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

/** Mirrors backend `ChatRequest` (not in types.ts). */
export interface ChatRequest {
  message: string
  user_id?: string
  session_id?: string
}

/**
 * POST /api/v1/chat/stream and consume the SSE response. Calls onStep for each
 * `step` event; resolves with the `final` payload; rejects on `error`, a non-2xx
 * response (ApiError with status), or a stream that ends without `final`.
 */
export async function streamChat(
  req: ChatRequest,
  onStep: (e: StreamStepEvent) => void,
  signal?: AbortSignal,
): Promise<ChatResponse> {
  const res = await fetch(`${API_BASE}/api/v1/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(req),
    signal,
  })

  if (!res.ok) {
    let message = `Request failed (${res.status})`
    let detail: string | null = null
    try {
      const body = await res.json()
      if (typeof body?.detail === 'string') {
        detail = body.detail
        message = body.detail
      }
    } catch {
      // ignore
    }
    throw new ApiError(message, res.status, null, detail)
  }
  if (!res.body) throw new Error('Stream response had no body')

  let final: ChatResponse | null = null
  let failure: Error | null = null
  const parser = createSseParser(({ event, data }) => {
    if (final || failure) return // nothing follows a terminal event
    try {
      if (event === 'step') onStep(JSON.parse(data) as StreamStepEvent)
      else if (event === 'final') final = JSON.parse(data) as ChatResponse
      else if (event === 'error') {
        const err = JSON.parse(data) as StreamErrorEvent
        failure = new Error(err.message || 'Stream error')
      }
    } catch {
      failure = new Error('Malformed stream event')
    }
  })

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  try {
    while (!final && !failure) {
      const { done, value } = await reader.read()
      if (done) break
      parser.push(decoder.decode(value, { stream: true }))
    }
    if (!final && !failure) {
      parser.push(decoder.decode())
      parser.flush()
    }
  } finally {
    reader.cancel().catch(() => {})
  }

  if (failure) throw failure
  if (!final) throw new Error('Stream ended without a final event')
  return final
}

export function fetchMetrics(): Promise<MetricsResponse> {
  return request<MetricsResponse>('/api/v1/metrics')
}

export function fetchComplianceConfig(): Promise<ComplianceConfigResponse> {
  return request<ComplianceConfigResponse>('/api/v1/compliance/config')
}

export const api = {
  getState: () => request<AppStateResponse>('/api/v1/state'),
  getLlmHealth: () => request<LlmHealthResponse>('/api/v1/health/llm'),
  getContests: () => request<ContestListResponse>('/api/v1/contests'),
  simulateToss: () => post<TossEventResponse>('/api/v1/simulate-toss'),
  approveSwap: (proposalId?: string) =>
    post<ApproveSwapResponse>(
      '/api/v1/approve-swap',
      proposalId ? { proposal_id: proposalId } : {},
    ),
  sendChat: (message: string) =>
    post<ChatResponse>('/api/v1/chat', { message, user_id: DEMO_USER_ID }),
  chat: (req: ChatRequest) => post<ChatResponse>('/api/v1/chat', req),
  confirmBooking: (proposalId: string) =>
    post<BookingActionResponse>('/api/v1/confirm-booking', {
      user_id: DEMO_USER_ID,
      proposal_id: proposalId,
    }),
  cancelBooking: (proposalId: string) =>
    post<BookingActionResponse>('/api/v1/cancel-booking', {
      user_id: DEMO_USER_ID,
      proposal_id: proposalId,
    }),
  resetDemo: () => post<AppStateResponse>('/api/v1/reset'),
}
