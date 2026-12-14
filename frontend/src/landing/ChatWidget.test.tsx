import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ChatResponse, StreamStepEvent } from '../types'
import type { MatchDay } from './useMatchDay'

const hook = vi.hoisted(() => ({
  state: {
    send: vi.fn(),
    steps: [] as StreamStepEvent[],
    currentStep: null as StreamStepEvent | null,
    loading: false,
    error: null as string | null,
    reset: vi.fn(),
    sessionId: 'session-test-1',
  },
}))

vi.mock('../useChatStream', () => ({ useChatStream: () => hook.state }))

import { ChatWidget } from './ChatWidget'
import { clearSession, setSession } from '../auth'

beforeAll(() => {
  window.matchMedia = ((q: string) => ({
    matches: false,
    media: q,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
  Element.prototype.scrollIntoView = vi.fn()
})

beforeEach(() => {
  setSession({
    access_token: 't',
    token_type: 'bearer',
    expires_at: new Date(Date.now() + 3600_000).toISOString(),
    user_id: 'usr_901',
    role: 'user',
  })
})

afterEach(() => {
  clearSession()
  cleanup()
  hook.state.send = vi.fn()
  hook.state.steps = []
  hook.state.currentStep = null
  hook.state.error = null
})

const matchDay: MatchDay = {
  snapshot: null,
  health: null,
  loading: false,
  error: null,
  refresh: async () => {},
  apply: () => {},
}

function open() {
  render(<ChatWidget matchDay={matchDay} />)
  fireEvent.click(screen.getByRole('button', { name: /ask twelfthman/i }))
}

describe('ChatWidget login prompt', () => {
  it('asks for login on first send without a session and does not send', async () => {
    clearSession()
    open()
    fireEvent.change(screen.getByLabelText('Message Twelfthman'), { target: { value: 'hello' } })
    fireEvent.submit(screen.getByLabelText('Message Twelfthman').closest('form')!)
    await waitFor(() => expect(screen.getByRole('button', { name: /usr_901/ })).toBeTruthy())
    expect(hook.state.send).not.toHaveBeenCalled()
  })
})

describe('ChatWidget streaming', () => {
  it('shows the step indicator while the stream is loading', async () => {
    hook.state.send = vi.fn(() => new Promise<ChatResponse | null>(() => {}))
    const s: StreamStepEvent = { step: 'RETRIEVING', label: 'Searching the rules' }
    hook.state.steps = [s]
    hook.state.currentStep = s
    open()
    fireEvent.change(screen.getByLabelText('Message Twelfthman'), {
      target: { value: 'hello' },
    })
    fireEvent.submit(screen.getByLabelText('Message Twelfthman').closest('form')!)
    await waitFor(() => expect(screen.getAllByText('Searching the rules').length).toBeGreaterThan(0))
  })

  it('renders the captain card from the response', async () => {
    hook.state.send = vi.fn(async () => ({
      answer: 'My pick below.',
      captain_pick: {
        captain: { player_id: '1', name: 'Virat Kohli', team: 'IND', role: 'BAT', score: 92.5 },
        vice_captain: { player_id: '2', name: 'Jasprit Bumrah', team: 'IND', role: 'BOWL', score: 88 },
        candidates: [],
        rationale: 'Highest venue average.',
      },
    })) as unknown as typeof hook.state.send
    open()
    const input = screen.getByLabelText('Message Twelfthman')
    fireEvent.change(input, { target: { value: 'who is captain' } })
    fireEvent.submit(input.closest('form')!)
    await waitFor(() => expect(screen.getByText('Virat Kohli')).toBeTruthy())
  })
})

describe('ChatWidget mobile layout', () => {
  it('is full-screen on phones with a 44px close button, floating at md+', () => {
    open()
    const dialog = screen.getByRole('dialog')
    expect(dialog.className).toContain('inset-0')
    expect(dialog.className).toContain('h-[100dvh]')
    expect(dialog.className).toContain('md:inset-auto')
    expect(dialog.className).not.toContain('sm:inset-auto')
    const close = screen.getByRole('button', { name: /close chat/i })
    expect(close.className).toContain('min-h-11')
    expect(close.className).toContain('min-w-11')
  })

  it('treats widths below 768px as mobile (modal dialog)', () => {
    const original = window.matchMedia
    window.matchMedia = ((q: string) => ({
      matches: q === '(max-width: 767px)',
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    })) as unknown as typeof window.matchMedia
    try {
      open()
      expect(screen.getByRole('dialog').getAttribute('aria-modal')).toBe('true')
    } finally {
      window.matchMedia = original
    }
  })
})
