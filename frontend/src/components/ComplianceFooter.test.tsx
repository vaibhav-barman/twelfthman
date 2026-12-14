import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { ComplianceFooter } from './ComplianceFooter'
import type { ComplianceConfigResponse } from '../types'

const config: ComplianceConfigResponse = {
  mode: 'denylist',
  default_min_age: 18,
  regions: [
    { code: 'TX', name: 'Texas', min_age: 18, paid_contests_allowed: true, notes: '' },
    { code: 'AL', name: 'Alabama', min_age: 19, paid_contests_allowed: true, notes: '' },
    { code: 'AZ', name: 'Arizona', min_age: 21, paid_contests_allowed: false, notes: '' },
  ],
  responsible_gaming: {
    helpline_label: 'Call 1-800-GAMBLER',
    helpline_url: 'https://example.org/helpline',
    links: [{ label: 'Self-exclusion', url: 'https://example.org/self-exclude' }],
    age_notice: 'Must be of legal age.',
  },
  disclaimer: 'Advice only — not affiliated with any fantasy sports operator. Test copy.',
  synthetic: true,
}

afterEach(cleanup)

describe('ComplianceFooter', () => {
  it('renders disclaimer, helpline and help links from config', () => {
    render(<ComplianceFooter config={config} />)
    expect(screen.getByText(/Test copy/)).toBeTruthy()
    const helpline = screen.getByRole('link', { name: /1-800-GAMBLER/ })
    expect(helpline.getAttribute('href')).toBe('https://example.org/helpline')
    const link = screen.getByRole('link', { name: /Self-exclusion/ })
    expect(link.getAttribute('href')).toBe('https://example.org/self-exclude')
    for (const a of [helpline, link]) {
      expect(a.getAttribute('target')).toBe('_blank')
      expect(a.getAttribute('rel')).toBe('noopener noreferrer')
    }
  })

  it('derives the age notice from region minimum ages', () => {
    render(<ComplianceFooter config={config} />)
    expect(screen.getByText(/18\+ only; 19\+ or 21\+ in some regions/)).toBeTruthy()
  })

  it('renders a static fallback with the stance when config is null', () => {
    render(<ComplianceFooter config={null} />)
    expect(screen.getByText(/Advice only — not affiliated with any fantasy sports operator/)).toBeTruthy()
    expect(screen.getByText(/18\+/)).toBeTruthy()
  })
})
