import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { CopilotDrawer, type DrawerMessage } from './CopilotDrawer'
import type { CaptainPickResult, Player, StreamStepEvent, SwapProposal } from '../types'

// jsdom lacks scrollIntoView
Element.prototype.scrollIntoView = vi.fn()

afterEach(cleanup)

const player = (id: string, name: string): Player => ({
  id,
  name,
  team: 'IND',
  role: 'BAT',
  credits: 9,
  playing_xi_status: 'CONFIRMED',
  recent_form_avg: 40,
  venue_avg: 45,
  batting_style: 'RHB',
  bowling_style: '',
  injury_note: null,
  is_captain: false,
  is_vice_captain: false,
  composite_score: 85,
  is_flagged: false,
})

const proposal: SwapProposal = {
  proposal_id: 'p1',
  user_id: 'u1',
  trigger: 'USER_CHAT',
  status: 'PENDING',
  out_player: player('a', 'Rohit Sharma'),
  in_player: player('b', 'Steve Smith'),
  credit_impact: -0.5,
  remaining_credits_after: 1.5,
  venue_avg_delta: 2,
  form_avg_delta: 3,
  composite_score_delta: 5,
  constraints: {
    credit_cap_ok: true,
    resulting_credits_used: 98.5,
    resulting_credits_left: 1.5,
    role_balance_ok: true,
    resulting_role_counts: {},
    max_per_team_ok: true,
    resulting_team_counts: {},
    playing_xi_confirmed: true,
  },
  explanation: 'Better at this venue.',
  provider_used: 'test',
  alternatives: [],
  evidence: [],
  key_factors: [],
}

const pick: CaptainPickResult = {
  captain: { player_id: '1', name: 'Virat Kohli', team: 'IND', role: 'BAT', score: 92.5, reason: '' },
  vice_captain: { player_id: '2', name: 'Jasprit Bumrah', team: 'IND', role: 'BOWL', score: 88, reason: '' },
  candidates: [],
  rationale: 'Highest venue average.',
  provider_used: 'test',
}

function renderDrawer(over: Partial<React.ComponentProps<typeof CopilotDrawer>> = {}) {
  return render(
    <CopilotDrawer
      modeBadge="Read-Only Q&A Mode"
      pendingProposal={null}
      pendingBooking={null}
      messages={[]}
      llmHealth={null}
      isSending={false}
      isApproving={false}
      bookingBusy={null}
      onSendMessage={vi.fn()}
      onApproveSwap={vi.fn()}
      onConfirmBooking={vi.fn()}
      onCancelBooking={vi.fn()}
      {...over}
    />,
  )
}

describe('CopilotDrawer streaming UI', () => {
  it('shows the step indicator while sending', () => {
    const routing: StreamStepEvent = { step: 'ROUTING', label: 'Understanding your question' }
    const retrieving: StreamStepEvent = { step: 'RETRIEVING', label: 'Searching the rules' }
    renderDrawer({ isSending: true, steps: [routing, retrieving], currentStep: retrieving })
    const status = screen.getAllByRole('status')[0]
    expect(status.textContent).toContain('Searching the rules')
    expect(status.textContent).toContain('Understanding your question')
  })

  it('shows no indicator when idle', () => {
    renderDrawer()
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('renders the captain card for a message with captain_pick', () => {
    const msg: DrawerMessage = {
      id: 'a1',
      role: 'assistant',
      text: 'Here is my pick.',
      timestamp: '10:00',
      captain_pick: pick,
    }
    renderDrawer({ messages: [msg] })
    expect(screen.getByText('Virat Kohli')).toBeTruthy()
    expect(screen.getByText(/Highest venue average/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /approve/i })).toBeNull()
  })

  it('still shows Approve for a pending proposal', () => {
    renderDrawer({ pendingProposal: proposal })
    expect(screen.getByRole('button', { name: /approve/i })).toBeTruthy()
  })
})

describe('CopilotDrawer bottom sheet', () => {
  it('is a bottom sheet below md with a drag handle and 44px chips', () => {
    render(
      <CopilotDrawer
        modeBadge="Read-Only Q&A Mode"
        pendingProposal={null}
        pendingBooking={null}
        messages={[]}
        llmHealth={null}
        isSending={false}
        isApproving={false}
        bookingBusy={null}
        onSendMessage={() => {}}
        onApproveSwap={() => {}}
        onConfirmBooking={() => {}}
        onCancelBooking={() => {}}
      />
    )
    const aside = screen.getByRole('complementary', { name: /co-pilot/i })
    expect(aside.className).toContain('max-h-[85dvh]')
    expect(aside.className).toContain('rounded-t-3xl')
    expect(aside.className).toContain('md:rounded-3xl')
    expect(screen.getByTestId('sheet-handle').className).toContain('md:hidden')
    expect(screen.getByRole('button', { name: /safe backup batter/i }).className).toContain('min-h-11')
    expect(screen.getByRole('button', { name: /send message/i }).className).toContain('min-w-11')
  })
})
