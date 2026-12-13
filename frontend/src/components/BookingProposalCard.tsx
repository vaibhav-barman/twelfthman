import { AlertTriangle, CheckCircle2, ShieldCheck, Ticket, XCircle } from 'lucide-react'
import type { BookingProposal } from '../types'

interface BookingProposalCardProps {
  proposal: BookingProposal
  busy: 'confirm' | 'cancel' | null
  onConfirm: () => void
  onCancel: () => void
}

export function BookingProposalCard({
  proposal,
  busy,
  onConfirm,
  onCancel,
}: BookingProposalCardProps) {
  const fee = proposal.entry_fee === 0 ? 'Free' : `$${proposal.entry_fee.toFixed(2)}`
  const blocked = proposal.checks.some((c) => c.blocking && !c.passed)

  return (
    <div
      role="region"
      aria-label="Pending Contest Booking Card"
      className="w-full rounded-xl border border-amber-500/45 bg-[#131C31] p-3.5"
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-300">
          <Ticket className="h-3.5 w-3.5" aria-hidden="true" />
          Pending Contest Booking
        </div>
        <span className="rounded-full border border-amber-500/30 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold text-amber-200">
          Needs Confirm
        </span>
      </div>

      <div className="mt-3 flex items-start justify-between gap-3 rounded-lg border border-slate-800 bg-[#0B1120] p-2.5">
        <div className="min-w-0">
          <p className="text-xs font-semibold text-slate-100">{proposal.contest.name}</p>
          <p className="font-mono text-[11px] text-slate-400 tabular-nums">
            Saved XI · {proposal.team_credits_used.toFixed(1)} Cr
          </p>
        </div>
        <div className="shrink-0 text-right font-mono tabular-nums">
          <p className="text-xs font-semibold text-emerald-300">{fee}</p>
          <p className="text-[11px] text-slate-400">
            ${proposal.wallet_before.toFixed(2)} → ${proposal.wallet_after.toFixed(2)}
          </p>
        </div>
      </div>

      <ul className="mt-2.5 space-y-1 text-[11px]">
        {proposal.checks.map((check) => {
          const Icon = check.passed ? CheckCircle2 : check.blocking ? XCircle : AlertTriangle
          const tone = check.passed
            ? 'text-emerald-400'
            : check.blocking
              ? 'text-red-400'
              : 'text-amber-400'
          return (
            <li key={check.code} className="flex gap-1.5">
              <Icon className={`mt-0.5 h-3 w-3 shrink-0 ${tone}`} aria-hidden="true" />
              <span className={check.passed ? 'text-slate-300' : tone}>
                <span className="sr-only">
                  {check.passed ? 'Passed: ' : check.blocking ? 'Failed: ' : 'Warning: '}
                </span>
                <span className="font-semibold">{check.label}</span>
                {check.detail && (
                  <span className={check.passed ? 'text-slate-400' : ''}> · {check.detail}</span>
                )}
              </span>
            </li>
          )
        })}
      </ul>

      <div className="mt-3 flex gap-2">
        <button
          type="button"
          onClick={onConfirm}
          disabled={busy !== null || blocked}
          className="inline-flex flex-1 items-center justify-center gap-2 rounded-lg bg-emerald-500 px-4 py-2.5 text-xs font-bold text-slate-950 transition-colors duration-150 hover:bg-emerald-400 active:bg-emerald-600 disabled:cursor-not-allowed disabled:opacity-60"
        >
          <ShieldCheck className="h-4 w-4" aria-hidden="true" />
          {busy === 'confirm' ? 'Booking…' : `Confirm booking (${fee})`}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={busy !== null}
          className="rounded-lg border border-slate-700 px-3 py-2.5 text-xs font-semibold text-slate-300 transition-colors duration-150 hover:border-slate-500 hover:text-slate-100 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {busy === 'cancel' ? 'Cancelling…' : 'Cancel'}
        </button>
      </div>
      <p className="mt-1.5 text-center text-[10.5px] text-slate-400">
        Nothing is booked until you confirm.
      </p>
    </div>
  )
}
