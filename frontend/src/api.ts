import type {
  AppStateResponse,
  ApproveSwapResponse,
  BookingActionResponse,
  ChatResponse,
  ContestListResponse,
  LlmHealthResponse,
  MetricsResponse,
  TossEventResponse,
} from './types'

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

export function fetchMetrics(): Promise<MetricsResponse> {
  return request<MetricsResponse>('/api/v1/metrics')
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
