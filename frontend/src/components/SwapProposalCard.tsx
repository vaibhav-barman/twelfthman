import { ArrowRight, CheckCircle2, ShieldCheck, Sparkles } from 'lucide-react'
import type { SwapProposal } from '../types'

interface SwapProposalCardProps {
  proposal: SwapProposal
  isApproving: boolean
  onApprove: () => void
}

export function SwapProposalCard({
  proposal,
  isApproving,
  onApprove,
}: SwapProposalCardProps) {
  const creditDeltaText =
    proposal.credit_impact < 0
      ? `Frees ${Math.abs(proposal.credit_impact).toFixed(1)} Cr`
      : proposal.credit_impact > 0
        ? `+${proposal.credit_impact.toFixed(1)} Cr`
        : '0.0 Cr change'

  return (
    <div
      role="region"
      aria-label="Pending Swap Proposal Card"
      className="rounded-xl border border-amber-500/45 bg-[#131C31] p-3.5"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-300">
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          Pending Swap Proposal
        </div>
        <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold text-amber-200">
          {proposal.trigger === 'TOSS_WEBHOOK' ? 'Toss Webhook' : 'User Request'}
        </span>
      </div>

      {/* OUT -> IN comparison */}
      <div className="mt-3 grid grid-cols-[1fr_auto_1fr] items-center gap-2 rounded-lg border border-slate-800 bg-[#0B1120] p-2.5">
        <div className="min-w-0">
          <span className="block font-mono text-[10px] font-bold uppercase text-red-400">
            OUT · {proposal.out_player.playing_xi_status}
          </span>
          <p className="truncate text-xs font-semibold text-slate-100">
            {proposal.out_player.name}
          </p>
          <p className="font-mono text-[11px] text-slate-400 tabular-nums">
            {proposal.out_player.team} · {proposal.out_player.credits.toFixed(1)} Cr · V{' '}
            {proposal.out_player.venue_avg.toFixed(1)}
          </p>
        </div>

        <div className="flex h-7 w-7 items-center justify-center rounded-full bg-slate-800 text-amber-400">
          <ArrowRight className="h-4 w-4" aria-hidden="true" />
        </div>

        <div className="min-w-0 text-right">
          <span className="block font-mono text-[10px] font-bold uppercase text-emerald-400">
            IN · CONFIRMED
          </span>
          <p className="truncate text-xs font-semibold text-slate-100">
            {proposal.in_player.name}
          </p>
          <p className="font-mono text-[11px] text-emerald-300 tabular-nums">
            {proposal.in_player.team} · {proposal.in_player.credits.toFixed(1)} Cr · V{' '}
            {proposal.in_player.venue_avg.toFixed(1)}
          </p>
        </div>
      </div>

      {/* Deterministic Comparison Metrics */}
      <div className="mt-2.5 grid grid-cols-3 gap-1.5 text-center font-mono text-[11px] tabular-nums">
        <div className="rounded-lg border border-slate-800 bg-[#0B1120] px-2 py-1.5">
          <span className="block text-[10px] text-slate-400">Credit Impact</span>
          <span className="font-semibold text-emerald-400">{creditDeltaText}</span>
        </div>
        <div className="rounded-lg border border-slate-800 bg-[#0B1120] px-2 py-1.5">
          <span className="block text-[10px] text-slate-400">Credits After</span>
          <span className="font-semibold text-slate-100">
            {proposal.remaining_credits_after.toFixed(1)} Cr Left
          </span>
        </div>
        <div className="rounded-lg border border-slate-800 bg-[#0B1120] px-2 py-1.5">
          <span className="block text-[10px] text-slate-400">Venue / Form</span>
          <span className="font-semibold text-amber-300">
            {proposal.in_player.venue_avg.toFixed(1)} / {proposal.in_player.recent_form_avg.toFixed(1)}
          </span>
        </div>
      </div>

      {/* Deterministic Constraint Pills */}
      <div className="mt-2.5 flex flex-wrap gap-1.5 text-[10.5px]">
        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-emerald-300">
          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
          {proposal.constraints.resulting_credits_used.toFixed(1)}/100 Cr
        </span>
        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-emerald-300">
          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
          Role Balanced
        </span>
        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-emerald-300">
          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
          IND {proposal.constraints.resulting_team_counts.IND} / AUS{' '}
          {proposal.constraints.resulting_team_counts.AUS} (≤7)
        </span>
      </div>

      <p className="mt-2.5 text-xs leading-relaxed text-slate-300">{proposal.explanation}</p>

      <button
        type="button"
        onClick={onApprove}
        disabled={isApproving}
        className="mt-3 inline-flex w-full items-center justify-center gap-2 rounded-lg bg-emerald-500 px-4 py-2.5 text-xs font-bold text-slate-950 transition-colors duration-150 hover:bg-emerald-400 active:bg-emerald-600 disabled:cursor-not-allowed disabled:opacity-60"
      >
        <ShieldCheck className="h-4 w-4" aria-hidden="true" />
        {isApproving
          ? 'Validating & Applying Swap…'
          : `Approve Swap (${proposal.out_player.name.split(' ').slice(-1)[0]} → ${proposal.in_player.name.split(' ').slice(-1)[0]})`}
      </button>
    </div>
  )
}
