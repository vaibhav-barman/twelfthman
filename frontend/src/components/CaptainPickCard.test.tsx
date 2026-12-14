import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { CaptainPickCard } from './CaptainPickCard'
import type { CaptainCandidate, CaptainPickResult } from '../types'

const cand = (id: string, name: string, score: number): CaptainCandidate => ({
  player_id: id,
  name,
  team: 'IND',
  role: 'BAT',
  score,
  reason: '',
})

const pick: CaptainPickResult = {
  captain: cand('1', 'Virat Kohli', 92.5),
  vice_captain: cand('2', 'Jasprit Bumrah', 88),
  candidates: [cand('3', 'Shubman Gill', 80.1), cand('4', 'Rishabh Pant', 77)],
  rationale: 'Kohli averages highest at this venue.',
  provider_used: 'test',
}

afterEach(cleanup)

describe('CaptainPickCard', () => {
  it('renders C, VC, candidates, rationale and advice-only note', () => {
    render(<CaptainPickCard pick={pick} />)
    const t = document.body.textContent ?? ''
    expect(t).toContain('Virat Kohli')
    expect(t).toContain('Jasprit Bumrah')
    expect(t).toContain('92.5')
    expect(t).toContain('Shubman Gill')
    expect(t).toContain('80.1')
    expect(t).toContain('Rishabh Pant')
    expect(t).toContain('Kohli averages highest at this venue.')
    expect(screen.queryByLabelText('Captain')).toBeTruthy()
    expect(screen.queryByLabelText('Vice-captain')).toBeTruthy()
    expect(t).toContain(
      'Advice only — set your captain in your fantasy app. TwelfthMan never changes your lineup without your approval.',
    )
    expect(screen.queryByRole('button')).toBeNull()
  })
})
