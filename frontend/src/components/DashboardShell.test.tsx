import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { DashboardShell } from './DashboardShell'

function mockWidth(width: number) {
  vi.stubGlobal('matchMedia', (q: string) => {
    const min = /min-width:\s*(\d+)px/.exec(q)
    return {
      matches: min ? width >= Number(min[1]) : false,
      media: q,
      addEventListener: () => {},
      removeEventListener: () => {},
    }
  })
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function shell() {
  return render(
    <DashboardShell
      match={<p>match-panel</p>}
      roster={<p>roster-panel</p>}
      copilot={<p>copilot-panel</p>}
    />
  )
}

describe('DashboardShell', () => {
  it('shows tabs and only the active panel below md', () => {
    mockWidth(375)
    shell()
    const tabs = screen.getAllByRole('tab')
    expect(tabs.map((t) => t.textContent)).toEqual(['Match', 'Saved XI', 'Co-Pilot'])
    expect(screen.getByText('match-panel').closest('[role=tabpanel]')?.hasAttribute('hidden') ?? false).toBe(false)
    expect(screen.getByText('roster-panel').closest('[role=tabpanel]')!.hasAttribute('hidden')).toBe(true)
    expect(screen.getByText('copilot-panel').closest('[role=tabpanel]')!.hasAttribute('hidden')).toBe(true)
    fireEvent.click(screen.getByRole('tab', { name: 'Co-Pilot' }))
    expect(screen.getByRole('tab', { name: 'Co-Pilot' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('copilot-panel').closest('[role=tabpanel]')?.hasAttribute('hidden') ?? false).toBe(false)
    expect(screen.getByText('match-panel').closest('[role=tabpanel]')!.hasAttribute('hidden')).toBe(true)
  })

  it('tabs have 44px tap targets and the bar is safe-area padded', () => {
    mockWidth(375)
    shell()
    for (const tab of screen.getAllByRole('tab')) {
      expect(tab.className).toContain('min-h-11')
      expect(tab.className).toContain('min-w-11')
    }
    expect(screen.getByRole('tablist').className).toContain('pb-safe-bottom')
  })

  it('shows all panels and no tabs at md and up', () => {
    mockWidth(768)
    shell()
    expect(screen.queryByRole('tab')).toBeNull()
    for (const t of ['match-panel', 'roster-panel', 'copilot-panel']) {
      expect(screen.getByText(t).closest('[hidden]')).toBeNull()
    }
  })

  it.each([375, 768, 1280])('matches snapshot at %ipx', (w) => {
    mockWidth(w)
    const { container } = shell()
    expect(container).toMatchSnapshot()
  })
})
