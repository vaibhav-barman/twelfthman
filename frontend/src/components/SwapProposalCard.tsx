import { ArrowRight, Check } from 'lucide-react'
import type { SwapProposal } from '../types'

interface SwapProposalCardProps {
  proposal: SwapProposal
  isApproving: boolean
  onApprove: () => void
}

export function SwapProposalCard({ proposal, isApproving, onApprove }: SwapProposalCardProps) {
  const creditDeltaText =
    proposal.credit_impact < 0
      ? `Frees ${Math.abs(proposal.credit_impact).toFixed(1)}`
      : proposal.credit_impact > 0
        ? `+${proposal.credit_impact.toFixed(1)}`
        : 'No change'
  const { out_player: out, in_player: incoming, constraints } = proposal

  return (
    <div
      role="region"
      aria-label="Pending Swap Proposal Card"
      className="rounded-2xl border border-tm-accent bg-white p-3.5 text-[13px]"
    >
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="text-[15px] font-bold">Swap waiting for you</h3>
        <span className="text-xs text-tm-muted">
          {proposal.trigger === 'TOSS_WEBHOOK' ? 'From the toss update' : 'You asked'}
        </span>
      </div>

      <div className="mt-2.5 grid grid-cols-[1fr_auto_1fr] items-center gap-2">
        <div className="min-w-0 rounded-xl bg-tm-bad-soft px-3 py-2">
          <p className="text-xs font-bold text-tm-bad">
            Out: {out.playing_xi_status.replace(/_/g, ' ').toLowerCase()}
          </p>
          <p className="break-words font-bold">{out.name}</p>
          <p className="text-xs text-tm-muted">
            {out.team} · {out.credits.toFixed(1)} Cr
          </p>
        </div>

        <ArrowRight className="h-4 w-4 text-tm-muted" aria-label="replaced by" />

        <div className="min-w-0 rounded-xl bg-tm-accent-soft px-3 py-2">
          <p className="text-xs font-bold text-tm-accent-deep">In: confirmed</p>
          <p className="break-words font-bold">{incoming.name}</p>
          <p className="text-xs text-tm-muted">
            {incoming.team} · {incoming.credits.toFixed(1)} Cr
          </p>
        </div>
      </div>

      <dl className="mt-2.5 grid grid-cols-3 gap-2 rounded-lg bg-tm-mist px-3 py-2">
        <div>
          <dt className="text-xs text-tm-muted">Credits</dt>
          <dd className="font-semibold">{creditDeltaText}</dd>
        </div>
        <div>
          <dt className="text-xs text-tm-muted">Left after</dt>
          <dd className="font-semibold">{proposal.remaining_credits_after.toFixed(1)}</dd>
        </div>
        <div>
          <dt className="text-xs text-tm-muted">Venue / form</dt>
          <dd className="font-semibold">
            {incoming.venue_avg.toFixed(1)} / {incoming.recent_form_avg.toFixed(1)}
          </dd>
        </div>
      </dl>

      <ul className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs font-semibold">
        {[
          `${constraints.resulting_credits_used.toFixed(1)} of 100 credits`,
          'Roles balanced',
          `IND ${constraints.resulting_team_counts.IND} / AUS ${constraints.resulting_team_counts.AUS} (7 max)`,
        ].map((label) => (
          <li key={label} className="flex items-center gap-1">
            <Check className="h-3.5 w-3.5 text-tm-ok" strokeWidth={2.5} aria-hidden="true" />
            {label}
          </li>
        ))}
      </ul>

      <p className="mt-2.5 leading-relaxed text-tm-muted">{proposal.explanation}</p>

      <button
        type="button"
        onClick={onApprove}
        disabled={isApproving}
        className="mt-3 h-11 w-full rounded-full bg-tm-accent px-4 text-sm font-bold text-white transition-colors hover:bg-tm-accent-deep disabled:cursor-not-allowed disabled:opacity-55"
      >
        {isApproving
          ? 'Checking and applying…'
          : `Approve swap (${out.name.split(' ').slice(-1)[0]} → ${incoming.name.split(' ').slice(-1)[0]})`}
      </button>
      <p className="mt-1.5 text-center text-xs text-tm-muted">
        Your team changes only if you approve.
      </p>
    </div>
  )
}
