import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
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

beforeAll(() => {
  window.matchMedia = ((q: string) => ({
    matches: false,
    media: q,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia
  Element.prototype.scrollIntoView = vi.fn()
})

afterEach(() => {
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
