import { AlertOctagon, CheckCircle2, Users } from 'lucide-react'
import type { Player, PlayerRole, RosterState } from '../types'

interface SavedRosterPanelProps {
  roster: RosterState
  availablePoolCount: number
}

const ROLE_SECTIONS: { role: PlayerRole; label: string; bounds: string }[] = [
  { role: 'WK', label: 'Wicketkeeper', bounds: '1–4' },
  { role: 'BAT', label: 'Batters', bounds: '3–6' },
  { role: 'AR', label: 'All-Rounders', bounds: '1–4' },
  { role: 'BOWL', label: 'Bowlers', bounds: '3–6' },
]

function PlayerCard({ player }: { player: Player }) {
  const flagged = player.is_flagged

  return (
    <article
      className={`rounded-xl border px-3 py-2.5 transition-colors duration-150 ${
        flagged
          ? 'injured-pulse-card border-red-500/80 bg-red-950/35'
          : 'border-slate-800/90 bg-[#0B1120] hover:border-slate-700'
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="truncate text-[13px] font-semibold text-slate-100">
              {player.name}
            </span>
            {player.is_captain && (
              <span
                className="rounded bg-amber-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-amber-300"
                title="Captain — 2.0x fantasy points"
              >
                C · 2x
              </span>
            )}
            {player.is_vice_captain && (
              <span
                className="rounded bg-emerald-500/20 px-1.5 py-0.5 font-mono text-[10px] font-bold text-emerald-300"
                title="Vice-Captain — 1.5x fantasy points"
              >
                VC · 1.5x
              </span>
            )}
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
            <span
              className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-bold ${
                player.team === 'IND'
                  ? 'bg-sky-500/15 text-sky-300'
                  : 'bg-amber-500/15 text-amber-300'
              }`}
            >
              {player.team}
            </span>
            <span className="tabular-nums">Venue {player.venue_avg.toFixed(1)}</span>
            <span className="text-slate-600" aria-hidden="true">
              ·
            </span>
            <span className="tabular-nums">Form {player.recent_form_avg.toFixed(1)}</span>
          </div>
        </div>

        <div className="shrink-0 text-right">
          <span className="block font-mono text-xs font-bold text-slate-100 tabular-nums">
            {player.credits.toFixed(1)} Cr
          </span>
          {flagged ? (
            <span className="mt-1 inline-flex items-center gap-1 rounded-full bg-red-500/20 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-red-300">
              <AlertOctagon className="h-3 w-3" aria-hidden="true" />
              {player.playing_xi_status}
            </span>
          ) : (
            <span className="mt-1 inline-flex items-center gap-1 text-[10.5px] font-medium text-emerald-400">
              <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
              Playing XI
            </span>
          )}
        </div>
      </div>

      {flagged && player.injury_note && (
        <p className="mt-2 rounded-lg border border-red-500/30 bg-red-500/10 px-2.5 py-1.5 text-[11px] font-medium text-red-200">
          Toss Alert: {player.injury_note} — 0 pts if left in XI at lock.
        </p>
      )}
    </article>
  )
}

export function SavedRosterPanel({
  roster,
  availablePoolCount,
}: SavedRosterPanelProps) {
  const creditPct = Math.min(100, (roster.total_credits_used / roster.credit_cap) * 100)

  return (
    <section
      aria-label="My Saved Fantasy XI"
      className="flex flex-col gap-4 rounded-2xl border border-slate-800/90 bg-[#10182A] p-4"
    >
      {/* Header & Credit Meter */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">My Saved Fantasy XI</h2>
          <p className="text-xs text-slate-400">
            11/11 selected · {availablePoolCount}-player verified match pool
          </p>
        </div>

        <div className="flex items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-700/80 bg-[#0B1120] px-2.5 py-1 font-mono text-xs text-slate-200 tabular-nums">
            <Users className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
            IND {roster.team_counts.IND ?? 0} · AUS {roster.team_counts.AUS ?? 0}
            <span className="text-[10px] text-slate-500">/7 max</span>
          </span>
          <span className="rounded-full border border-emerald-500/35 bg-emerald-500/15 px-3 py-1 font-mono text-xs font-bold text-emerald-300 tabular-nums">
            {roster.remaining_credits.toFixed(1)} Cr Left
          </span>
        </div>
      </div>

      {/* Live Salary Cap Meter */}
      <div className="rounded-xl border border-slate-800 bg-[#0B1120] p-3">
        <div className="mb-1.5 flex items-center justify-between text-xs tabular-nums">
          <span className="font-medium text-slate-300">Salary Cap Utilization</span>
          <span className="font-mono font-semibold text-slate-100">
            {roster.total_credits_used.toFixed(1)} / {roster.credit_cap.toFixed(1)} Cr
          </span>
        </div>
        <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
          <div
            className="h-full rounded-full bg-emerald-500 transition-all duration-300"
            style={{ width: `${creditPct}%` }}
          />
        </div>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400 tabular-nums">
          <span>
            Role Split: WK {roster.role_counts.WK} · BAT {roster.role_counts.BAT} · AR{' '}
            {roster.role_counts.AR} · BOWL {roster.role_counts.BOWL}
          </span>
          <span className="text-emerald-400">Deterministic Constraints Active</span>
        </div>
      </div>

      {/* Flagged Player Alert Banner */}
      {roster.has_unconfirmed_player && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl border border-red-500/50 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-100"
        >
          <div className="flex items-center gap-2">
            <AlertOctagon className="h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
            <span>
              <strong>{roster.flagged_players.map((p) => p.name).join(', ')}</strong> flagged at
              the toss. Review the Swap Proposal Card in the AI Co-Pilot drawer to approve a
              constraint-verified replacement.
            </span>
          </div>
        </div>
      )}

      {/* Role-Grouped Player Cards */}
      <div className="flex flex-col gap-4">
        {ROLE_SECTIONS.map(({ role, label, bounds }) => {
          const players = roster.players.filter((p) => p.role === role)
          return (
            <div key={role}>
              <div className="mb-2 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] font-bold text-slate-200">
                    {role}
                  </span>
                  <h3 className="text-xs font-semibold text-slate-200">{label}</h3>
                </div>
                <span className="font-mono text-[11px] text-slate-400 tabular-nums">
                  {players.length} selected ({bounds})
                </span>
              </div>

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {players.map((player) => (
                  <PlayerCard key={player.id} player={player} />
                ))}
              </div>
            </div>
          )
        })}
      </div>
    </section>
  )
}
