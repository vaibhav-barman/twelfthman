import { AlertOctagon, Check } from 'lucide-react'
import type { Player, PlayerRole, RosterState } from '../types'

interface SavedRosterPanelProps {
  roster: RosterState
  availablePoolCount: number
}

const ROLE_SECTIONS: { role: PlayerRole; label: string; bounds: string }[] = [
  { role: 'WK', label: 'Wicketkeeper', bounds: '1–4' },
  { role: 'BAT', label: 'Batters', bounds: '3–6' },
  { role: 'AR', label: 'All-rounders', bounds: '1–4' },
  { role: 'BOWL', label: 'Bowlers', bounds: '3–6' },
]

function PlayerRow({ player }: { player: Player }) {
  const flagged = player.is_flagged

  return (
    <li className={`py-3 ${flagged ? '-mx-3 rounded-xl bg-tm-bad-soft px-3' : ''}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 font-bold">
            {player.name}
            {player.is_captain && (
              <span
                className="rounded-full bg-tm-accent px-2 py-0.5 text-xs font-bold text-white"
                title="Captain, 2x fantasy points"
              >
                C · 2x
              </span>
            )}
            {player.is_vice_captain && (
              <span
                className="rounded-full bg-tm-accent-soft px-2 py-0.5 text-xs font-bold text-tm-accent-deep"
                title="Vice-captain, 1.5x fantasy points"
              >
                VC · 1.5x
              </span>
            )}
          </p>
          <p className="mt-0.5 text-sm text-tm-muted">
            {player.team} · Venue {player.venue_avg.toFixed(1)} · Form{' '}
            {player.recent_form_avg.toFixed(1)}
          </p>
        </div>

        <div className="shrink-0 text-right">
          <p className="font-bold">{player.credits.toFixed(1)} Cr</p>
          {flagged ? (
            <p className="mt-0.5 flex items-center justify-end gap-1 text-xs font-bold text-tm-bad">
              <AlertOctagon className="h-3.5 w-3.5" aria-hidden="true" />
              {player.playing_xi_status.replace(/_/g, ' ').toLowerCase()}
            </p>
          ) : (
            <p className="mt-0.5 flex items-center justify-end gap-1 text-xs font-semibold text-tm-ok">
              <Check className="h-3.5 w-3.5" strokeWidth={2.5} aria-hidden="true" />
              Playing XI
            </p>
          )}
        </div>
      </div>

      {flagged && player.injury_note && (
        <p className="mt-2 text-sm font-semibold text-tm-bad">
          Toss alert: {player.injury_note}. Scores 0 points if left in the XI at lock.
        </p>
      )}
    </li>
  )
}

export function SavedRosterPanel({ roster, availablePoolCount }: SavedRosterPanelProps) {
  const creditPct = Math.min(100, (roster.total_credits_used / roster.credit_cap) * 100)

  return (
    <section aria-label="My Saved Fantasy XI" className="py-5 sm:py-6 xl:px-2">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-extrabold tracking-tight">Your saved XI</h2>
          <p className="text-sm text-tm-muted">
            11 of 11 selected · {availablePoolCount}-player verified match pool
          </p>
        </div>
        <p className="text-right">
          <span className="block text-2xl font-bold">
            {roster.remaining_credits.toFixed(1)}
          </span>
          <span className="text-sm text-tm-muted">credits left</span>
        </p>
      </div>

      <div className="mt-4 border-y border-tm-line py-4">
        <div className="flex justify-between text-sm">
          <span className="font-semibold">Salary cap used</span>
          <span className="font-bold">
            {roster.total_credits_used.toFixed(1)} of {roster.credit_cap.toFixed(1)}
          </span>
        </div>
        <div aria-hidden="true" className="mt-2 h-1.5 overflow-hidden rounded-full bg-tm-line">
          <div
            className="h-full rounded-full bg-tm-ink transition-all duration-300"
            style={{ width: `${creditPct}%` }}
          />
        </div>
        <p className="mt-2 text-sm text-tm-muted">
          IND {roster.team_counts.IND ?? 0} · AUS {roster.team_counts.AUS ?? 0} (7 max per team) ·
          WK {roster.role_counts.WK} · BAT {roster.role_counts.BAT} · AR {roster.role_counts.AR} ·
          BOWL {roster.role_counts.BOWL}
        </p>
      </div>

      {roster.has_unconfirmed_player && (
        <div
          role="alert"
          className="mt-4 flex items-start gap-2 rounded-xl bg-tm-bad-soft px-4 py-3 text-sm text-tm-bad"
        >
          <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            <strong>{roster.flagged_players.map((p) => p.name).join(', ')}</strong> flagged at the
            toss. Approve the replacement in the AI co-pilot panel.
          </span>
        </div>
      )}

      {ROLE_SECTIONS.map(({ role, label, bounds }) => {
        const players = roster.players.filter((p) => p.role === role)
        return (
          <div key={role} className="mt-6">
            <div className="flex items-baseline justify-between gap-2 border-b border-tm-ink pb-2">
              <h3 className="text-sm font-bold">{label}</h3>
              <span className="text-xs text-tm-muted">
                {players.length} selected, {bounds} allowed
              </span>
            </div>
            <ul className="divide-y divide-tm-line">
              {players.map((player) => (
                <PlayerRow key={player.id} player={player} />
              ))}
            </ul>
          </div>
        )
      })}
    </section>
  )
}
