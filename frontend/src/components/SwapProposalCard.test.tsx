import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { SwapProposalCard } from './SwapProposalCard'
import type { Player, SwapProposal } from '../types'

const player = (id: string, name: string, team: 'IND' | 'AUS'): Player => ({
  id,
  name,
  team,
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

function makeProposal(over: Partial<SwapProposal> = {}): SwapProposal {
  return {
    proposal_id: 'p1',
    user_id: 'u1',
    trigger: 'USER_CHAT',
    status: 'PENDING',
    out_player: { ...player('a', 'Rohit Sharma', 'IND'), playing_xi_status: 'INJURED' },
    in_player: player('b', 'Steve Smith', 'AUS'),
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
      resulting_team_counts: { IND: 6, AUS: 5 },
      playing_xi_confirmed: true,
    },
    explanation: 'Smith is confirmed and strong here.',
    provider_used: 'fake',
    alternatives: [],
    evidence: [],
    key_factors: [],
    ...over,
  }
}

afterEach(cleanup)

const text = () => document.body.textContent ?? ''

describe('SwapProposalCard', () => {
  it('renders policy and stats evidence plus source file', () => {
    render(
      <SwapProposalCard
        proposal={makeProposal({
          evidence: [
            {
              kind: 'policy',
              section_title: 'Late Swap Rules',
              excerpt: 'Swaps lock at toss.',
              source_file: 'swaps.md',
              chunk_id: null,
            },
            {
              kind: 'stats',
              section_title: 'Venue stats',
              excerpt: 'Avg 45 at this ground.',
              chunk_id: null,
              source_file: null,
            },
          ],
        })}
        isApproving={false}
        onApprove={() => {}}
      />,
    )
    expect(text()).toContain('Evidence')
    expect(text()).toContain('Late Swap Rules')
    expect(text()).toContain('Swaps lock at toss.')
    expect(text()).toContain('swaps.md')
    expect(text()).toContain('Avg 45 at this ground.')
    expect(screen.queryByTestId('evidence-stats-icon')).toBeTruthy()
  })

  it('renders key factors under Why this swap', () => {
    render(
      <SwapProposalCard
        proposal={makeProposal({ key_factors: ['Confirmed in XI', 'Venue avg 45'] })}
        isApproving={false}
        onApprove={() => {}}
      />,
    )
    expect(text()).toContain('Why this swap')
    expect(text()).toContain('Confirmed in XI')
    expect(text()).toContain('Venue avg 45')
  })

  it('shows Approve only when PENDING', () => {
    const { unmount } = render(
      <SwapProposalCard proposal={makeProposal()} isApproving={false} onApprove={() => {}} />,
    )
    expect(screen.queryByRole('button', { name: /approve swap/i })).toBeTruthy()
    unmount()
    for (const status of ['APPROVED', 'DISMISSED'] as const) {
      const r = render(
        <SwapProposalCard
          proposal={makeProposal({ status })}
          isApproving={false}
          onApprove={() => {}}
          onDismiss={() => {}}
        />,
      )
      expect(screen.queryByRole('button', { name: /approve swap/i })).toBeNull()
      expect(screen.queryByRole('button', { name: /dismiss/i })).toBeNull()
      r.unmount()
    }
  })

  it('calls handlers and shows Dismiss only when provided', () => {
    const onApprove = vi.fn()
    const onDismiss = vi.fn()
    render(
      <SwapProposalCard
        proposal={makeProposal()}
        isApproving={false}
        onApprove={onApprove}
        onDismiss={onDismiss}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /approve swap/i }))
    fireEvent.click(screen.getByRole('button', { name: /dismiss/i }))
    expect(onApprove).toHaveBeenCalledTimes(1)
    expect(onDismiss).toHaveBeenCalledTimes(1)
  })

  it('renders without evidence or key factors', () => {
    for (const evidence of [undefined, []]) {
      const r = render(
        <SwapProposalCard
          proposal={makeProposal({ evidence })}
          isApproving={false}
          onApprove={() => {}}
        />,
      )
      expect(text()).toContain('Smith is confirmed and strong here.')
      expect(text()).not.toContain('Evidence')
      expect(screen.queryByRole('button', { name: /dismiss/i })).toBeNull()
      r.unmount()
    }
  })

  it('expands a long excerpt with show more', () => {
    const long = 'word '.repeat(80).trim()
    render(
      <SwapProposalCard
        proposal={makeProposal({
          evidence: [{ kind: 'policy', section_title: 'Long', excerpt: long, chunk_id: null, source_file: null }],
        })}
        isApproving={false}
        onApprove={() => {}}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /show more/i }))
    expect(screen.queryByRole('button', { name: /show less/i })).toBeTruthy()
  })
})
