import type {
  AppStateResponse,
  ApproveSwapResponse,
  ChatResponse,
  LlmHealthResponse,
  TossEventResponse,
} from './types'

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? ''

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
    try {
      const errBody = await res.json()
      if (typeof errBody?.detail === 'string') {
        message = errBody.detail
      } else if (errBody?.detail?.message) {
        message = `${errBody.detail.error_code ?? 'ERROR'}: ${errBody.detail.message}`
      }
    } catch {
      // ignore json parse failure
    }
    throw new Error(message)
  }

  return res.json() as Promise<T>
}

export const api = {
  getState: () => request<AppStateResponse>('/api/v1/state'),
  getLlmHealth: () => request<LlmHealthResponse>('/api/v1/health/llm'),
  simulateToss: () =>
    request<TossEventResponse>('/api/v1/simulate-toss', { method: 'POST' }),
  approveSwap: (proposalId?: string) =>
    request<ApproveSwapResponse>('/api/v1/approve-swap', {
      method: 'POST',
      body: JSON.stringify(proposalId ? { proposal_id: proposalId } : {}),
    }),
  sendChat: (message: string) =>
    request<ChatResponse>('/api/v1/chat', {
      method: 'POST',
      body: JSON.stringify({ message }),
    }),
  resetDemo: () =>
    request<AppStateResponse>('/api/v1/reset', { method: 'POST' }),
}
