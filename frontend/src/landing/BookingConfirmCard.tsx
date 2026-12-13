import { useState } from 'react'
import { AlertTriangle, ArrowRight, Check, CheckCircle2, X } from 'lucide-react'
import type { BookingProposal, EligibilityCheck } from '../types'
import { feeLabel, money } from './format'

export type CardStatus = 'pending' | 'confirmed' | 'cancelled' | 'superseded' | 'expired'

interface BookingConfirmCardProps {
  proposal: BookingProposal
  status: CardStatus
  busy: 'confirm' | 'cancel' | null
  error: string | null
  onConfirm: () => void
  onCancel: () => void
}

const CLOSED_NOTE: Record<Exclude<CardStatus, 'pending'>, string> = {
  confirmed: 'Booked. You’re in.',
  cancelled: 'Cancelled. Nothing was charged.',
  superseded: 'Replaced by a newer booking card below.',
  expired: 'No longer available. Ask again for a fresh card.',
}

/** Passing checks sit two to a row; anything that needs reading gets the full width. */
function CheckRow({ check, detailed }: { check: EligibilityCheck; detailed: boolean }) {
  const tone = check.passed ? 'ok' : check.blocking ? 'bad' : 'warn'
  const Icon = { ok: Check, warn: AlertTriangle, bad: X }[tone]
  const showDetail = Boolean(check.detail) && (detailed || tone !== 'ok')
  return (
    <li
      title={check.detail}
      className={`flex gap-1.5 rounded-md px-1.5 py-[3px] ${showDetail ? 'col-span-2' : ''} ${
        { ok: '', warn: 'bg-tm-warn-soft text-tm-warn', bad: 'bg-tm-bad-soft text-tm-bad' }[tone]
      }`}
    >
      <Icon
        className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${tone === 'ok' ? 'text-tm-ok' : ''}`}
        strokeWidth={2.5}
        aria-hidden="true"
      />
      <span className="leading-snug">
        <span className="sr-only">{{ ok: 'Passed: ', warn: 'Warning: ', bad: 'Failed: ' }[tone]}</span>
        <span className="font-semibold">{check.label}</span>
        {showDetail ? (
          <span className={`block ${tone === 'ok' ? 'text-tm-muted' : ''}`}>{check.detail}</span>
        ) : (
          <span className="sr-only">. {check.detail}</span>
        )}
      </span>
    </li>
  )
}

export function BookingConfirmCard({
  proposal,
  status,
  busy,
  error,
  onConfirm,
  onCancel,
}: BookingConfirmCardProps) {
  const [detailed, setDetailed] = useState(false)
  const open = status === 'pending'
  const passed = proposal.checks.filter((c) => c.passed).length
  const blocked = proposal.checks.some((c) => c.blocking && !c.passed)
  const { contest } = proposal

  return (
    <section
      aria-label={`Booking card for ${contest.name}`}
      className={`rounded-2xl border bg-white text-[13px] ${
        open ? 'border-tm-accent' : 'border-tm-line'
      }`}
    >
      <header className="flex items-start justify-between gap-3 px-3.5 pt-3">
        <div className="min-w-0">
          <h3 className="text-[15px] font-bold leading-snug">{contest.name}</h3>
          <p className="text-xs text-tm-muted">
            Prize pool {money(contest.prize_pool)} · {contest.spots_left} of {contest.spots_total}{' '}
            spots left
          </p>
        </div>
        <p className="shrink-0 text-right">
          <span className="block text-xs text-tm-muted">Entry</span>
          <span className="text-lg font-bold leading-none tabular-nums">
            {feeLabel(proposal.entry_fee)}
          </span>
        </p>
      </header>

      <dl className="mx-3.5 mt-2.5 flex items-center justify-between gap-3 rounded-lg bg-tm-mist px-3 py-2">
        <div className="flex items-center gap-1.5 tabular-nums">
          <dt className="text-tm-muted">{status === 'pending' ? 'Wallet' : 'Wallet at quote'}</dt>
          <dd className="flex items-center gap-1.5 font-semibold">
            {money(proposal.wallet_before)}
            <ArrowRight className="h-3.5 w-3.5 text-tm-muted" aria-label="becomes" />
            {money(proposal.wallet_after)}
          </dd>
        </div>
        <div className="text-xs text-tm-muted">
          <dt className="sr-only">Team</dt>
          <dd>
            Saved XI · {proposal.team_credits_used.toFixed(1)} credits
          </dd>
        </div>
      </dl>

      <div className="px-2 py-2 text-xs">
        <div className="flex items-center justify-between gap-2 px-1.5 pb-1">
          <p className="font-bold">
            {passed} of {proposal.checks.length} checks passed
          </p>
          <button
            type="button"
            onClick={() => setDetailed((v) => !v)}
            aria-expanded={detailed}
            className="font-semibold text-tm-accent hover:underline"
          >
            {detailed ? 'Hide details' : 'Show details'}
          </button>
        </div>
        <ul className="grid grid-cols-2 gap-x-1 gap-y-0.5">
          {proposal.checks.map((check) => (
            <CheckRow key={check.code} check={check} detailed={detailed} />
          ))}
        </ul>
      </div>

      {error && (
        <p role="alert" className="mx-3.5 mb-2 rounded-lg bg-tm-bad-soft px-3 py-2 text-tm-bad">
          <span className="font-semibold">Not booked.</span> {error}
        </p>
      )}

      {open ? (
        <div className="border-t border-tm-line px-3.5 pb-3 pt-2.5">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onConfirm}
              disabled={busy !== null || blocked}
              className="h-11 flex-1 rounded-full bg-tm-accent px-4 text-sm font-bold text-white transition-colors hover:bg-tm-accent-deep disabled:cursor-not-allowed disabled:opacity-55"
            >
              {busy === 'confirm'
                ? 'Booking…'
                : proposal.entry_fee === 0
                  ? 'Confirm booking'
                  : `Confirm booking · ${money(proposal.entry_fee)}`}
            </button>
            <button
              type="button"
              onClick={onCancel}
              disabled={busy !== null}
              className="h-11 rounded-full px-4 text-sm font-semibold text-tm-muted transition-colors hover:bg-tm-mist hover:text-tm-ink disabled:cursor-not-allowed disabled:opacity-55"
            >
              {busy === 'cancel' ? 'Cancelling…' : 'Cancel'}
            </button>
          </div>
          <p className="mt-1.5 text-center text-xs text-tm-muted">
            Nothing is booked until you confirm.
          </p>
        </div>
      ) : (
        <p
          className={`flex items-center gap-2 border-t border-tm-line px-3.5 py-2.5 font-semibold ${
            status === 'confirmed' ? 'text-tm-ok' : 'text-tm-muted'
          }`}
        >
          {status === 'confirmed' && <CheckCircle2 className="h-4 w-4" aria-hidden="true" />}
          {CLOSED_NOTE[status]}
        </p>
      )}
    </section>
  )
}
