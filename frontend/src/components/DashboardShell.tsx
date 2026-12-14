import { useState, type ReactNode } from 'react'
import { LayoutDashboard, MessageSquare, Users } from 'lucide-react'
import { MD_UP_QUERY, useMediaQuery } from '../useMediaQuery'

type TabId = 'match' | 'roster' | 'copilot'

const TABS: { id: TabId; label: string; Icon: typeof Users }[] = [
  { id: 'match', label: 'Match', Icon: LayoutDashboard },
  { id: 'roster', label: 'Saved XI', Icon: Users },
  { id: 'copilot', label: 'Co-Pilot', Icon: MessageSquare },
]

interface DashboardShellProps {
  match: ReactNode
  roster: ReactNode
  copilot: ReactNode
}

/**
 * Below md: one panel at a time behind a bottom-pinned tab bar (inactive panels stay
 * mounted but hidden, so the chat draft survives tab switches). At md and up: the
 * three-panel grid, unchanged.
 */
export function DashboardShell({ match, roster, copilot }: DashboardShellProps) {
  const wide = useMediaQuery(MD_UP_QUERY)
  const [active, setActive] = useState<TabId>('match')

  if (wide) {
    return (
      <div className="grid flex-1 grid-cols-1 items-start gap-6 xl:grid-cols-[320px_minmax(0,1fr)_420px]">
        {match}
        {roster}
        {copilot}
      </div>
    )
  }

  const panels: Record<TabId, ReactNode> = { match, roster, copilot }
  return (
    <div className="flex min-w-0 flex-1 flex-col pb-24">
      {TABS.map(({ id }) => (
        <div
          key={id}
          role="tabpanel"
          id={`panel-${id}`}
          aria-labelledby={`tab-${id}`}
          hidden={active !== id}
          className="min-w-0"
        >
          {panels[id]}
        </div>
      ))}
      <div
        role="tablist"
        aria-label="Dashboard panels"
        className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-3 border-t border-tm-line bg-white pb-safe-bottom"
      >
        {TABS.map(({ id, label, Icon }) => (
          <button
            key={id}
            id={`tab-${id}`}
            type="button"
            role="tab"
            aria-selected={active === id}
            aria-controls={`panel-${id}`}
            onClick={() => setActive(id)}
            className={`flex min-h-11 min-w-11 flex-col items-center justify-center gap-0.5 py-2 text-xs font-bold transition-colors ${
              active === id ? 'text-tm-accent' : 'text-tm-muted hover:text-tm-ink'
            }`}
          >
            <Icon className="h-5 w-5" aria-hidden="true" />
            {label}
          </button>
        ))}
      </div>
    </div>
  )
}
