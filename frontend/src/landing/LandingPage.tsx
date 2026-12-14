import { useEffect, useRef, useState } from 'react'
import { ArrowRight, ArrowUpRight, Plus } from 'lucide-react'
import { api } from '../api'
import { useSession } from '../auth'
import { InstallButton } from '../components/InstallButton'
import type { Contest, ContestEntry } from '../types'
import { ChatWidget, type ChatWidgetHandle } from './ChatWidget'
import { FieldPlot } from './FieldPlot'
import { bookingPrompt, countdown, feeLabel, money } from './format'
import { AgeGate } from '../components/AgeGate'
import { ComplianceFooter, useComplianceConfig } from '../components/ComplianceFooter'
import { Mark } from './Mark'
import { useMatchDay, type MatchDaySnapshot } from './useMatchDay'

const RULE_QUESTION = 'What are points for a maiden over?'
const BOOKING_REQUEST = 'Book me into the $10 head-to-head'

const FAQ = [
  {
    q: 'Can it spend money without asking me?',
    a: 'No. The chat can only prepare a booking. Your Confirm tap is what writes it, free contests included, and the eligibility checks run again at that moment.',
  },
  {
    q: 'Where do the answers about rules come from?',
    a: 'From four policy documents written for this demo: scoring, contest rules, KYC and withdrawals, and US state compliance. Answers name the section they used.',
  },
  {
    q: 'What happens if the AI providers are down?',
    a: 'Eligibility checks and booking cards are ordinary code, so they keep working with templated wording. Rule questions say the AI is unavailable instead of guessing.',
  },
  {
    q: 'Is any of this real money?',
    a: 'No. The match, the wallet, the contests and the policies are all synthetic.',
  },
]

/** Seconds left to lock, ticking locally from the value the server first reported. */
function useLockSeconds(snapshot: MatchDaySnapshot | null): number | null {
  const reported = snapshot?.state.match.lock_countdown_seconds
  const [deadline, setDeadline] = useState<number | null>(null)
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (reported === undefined) return
    setDeadline(Date.now() + reported * 1000)
    setNow(Date.now())
  }, [reported])

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])

  return deadline === null ? null : Math.max(0, Math.round((deadline - now) / 1000))
}

function ContestRow({
  contest,
  entries,
  locked,
  onBook,
}: {
  contest: Contest
  entries: ContestEntry[]
  locked: boolean
  onBook: (contest: Contest) => void
}) {
  const mine = entries.filter((e) => e.contest_id === contest.id).length
  const full = contest.spots_left <= 0
  const atLimit = mine >= contest.max_entries_per_user
  const blockedLabel = locked ? 'Locked' : full ? 'Full' : atLimit ? 'Entered' : null
  const filled = Math.min(100, (contest.spots_filled / Math.max(1, contest.spots_total)) * 100)

  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-5 gap-y-3 py-5 sm:grid-cols-[minmax(0,1fr)_5rem_auto]">
      <div className="min-w-0">
        <h3 className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-lg font-bold leading-snug">
          {contest.name}
          {mine > 0 && (
            <span className="rounded-full bg-tm-accent px-2.5 py-0.5 text-xs font-bold text-white">
              You’re in{mine > 1 ? ` ×${mine}` : ''}
            </span>
          )}
        </h3>
        <p className="mt-0.5 text-sm text-tm-muted">
          Prize pool {money(contest.prize_pool)} · {contest.spots_left.toLocaleString('en-US')} of{' '}
          {contest.spots_total.toLocaleString('en-US')} spots left
        </p>
        <div aria-hidden="true" className="mt-2 h-1 max-w-56 overflow-hidden rounded-full bg-tm-line">
          <div className="h-full rounded-full bg-tm-ink" style={{ width: `${filled}%` }} />
        </div>
      </div>

      <p className="text-right">
        <span className="block text-xs text-tm-muted">Entry</span>
        <span className="text-xl font-bold tabular-nums">{feeLabel(contest.entry_fee)}</span>
      </p>

      <button
        type="button"
        disabled={blockedLabel !== null}
        onClick={() => onBook(contest)}
        aria-label={blockedLabel ? `${contest.name}: ${blockedLabel}` : `Book ${contest.name} with AI`}
        className="col-span-2 h-11 rounded-full border border-tm-accent px-5 text-sm font-bold text-tm-accent transition-colors hover:bg-tm-accent hover:text-white disabled:cursor-not-allowed disabled:border-tm-line disabled:text-tm-muted disabled:hover:bg-transparent sm:col-span-1"
      >
        {blockedLabel ?? 'Book with AI'}
      </button>
    </li>
  )
}

export function LandingPage() {
  const compliance = useComplianceConfig()
  const matchDay = useMatchDay()
  const session = useSession()
  const { snapshot, loading, error, refresh, apply } = matchDay
  const chat = useRef<ChatWidgetHandle>(null)
  const lockSeconds = useLockSeconds(snapshot)
  const [resetting, setResetting] = useState(false)
  const [resetNote, setResetNote] = useState('')

  const state = snapshot?.state
  const match = state?.match
  const entries = state?.entries ?? []

  const resetDemo = async () => {
    setResetting(true)
    setResetNote('')
    try {
      const fresh = await api.resetDemo()
      chat.current?.reset()
      apply(fresh)
      setResetNote('Demo reset.')
    } catch {
      setResetNote('Reset failed. Check that the server is running.')
    } finally {
      setResetting(false)
    }
  }

  return (
    <AgeGate
      minAge={compliance?.default_min_age}
      helplineLabel={compliance?.responsible_gaming.helpline_label}
      helplineUrl={compliance?.responsible_gaming.helpline_url}
    >
    <div className="min-h-screen">
      <a
        href="#main"
        className="sr-only z-50 rounded-full bg-tm-ink px-4 py-2 text-sm font-bold text-white focus:not-sr-only focus:fixed focus:left-3 focus:top-3"
      >
        Skip to content
      </a>

      <header className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-4 sm:px-8 sm:py-6">
        <a href="/" className="flex items-center gap-2 text-lg font-extrabold tracking-tight">
          <Mark className="h-7 w-7 text-tm-accent" />
          Twelfthman
        </a>
        <nav aria-label="Main" className="flex items-center gap-7 text-sm font-semibold">
          <a href="#contests" className="hidden text-tm-muted hover:text-tm-ink sm:block">
            Contests
          </a>
          <a href="#how" className="hidden text-tm-muted hover:text-tm-ink sm:block">
            How it works
          </a>
          <InstallButton />
          <a href="/dashboard" className="flex items-center gap-1 hover:text-tm-accent">
            Open dashboard
            <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
          </a>
        </nav>
      </header>

      <main id="main">
        <section className="mx-auto grid max-w-6xl items-center gap-12 px-5 pb-20 pt-8 sm:px-8 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] lg:gap-10 lg:pb-28 lg:pt-10">
          <div>
            <h1 className="text-[2.75rem] font-extrabold leading-[1.02] tracking-[-0.035em] sm:text-6xl lg:text-[4.5rem]">
              Your twelfth man on match day.
            </h1>
            <p className="mt-6 max-w-[34rem] text-lg leading-relaxed text-tm-muted sm:text-xl">
              Twelfthman is an AI chatbot for fantasy cricket. Ask it a rule and it answers with
              the source. Tell it to book a contest and it checks you are eligible, then waits for
              your Confirm.
            </p>
            <button
              type="button"
              onClick={() => chat.current?.open({ draft: BOOKING_REQUEST })}
              className="mt-8 inline-flex h-14 items-center gap-3 rounded-full bg-tm-accent px-7 text-base font-bold text-white transition-colors hover:bg-tm-accent-deep"
            >
              Ask Twelfthman
              <ArrowRight className="h-5 w-5" aria-hidden="true" />
            </button>

            <ul className="mt-10 max-w-[34rem] border-t border-tm-line">
              {[
                { say: RULE_QUESTION, get: 'A cited answer' },
                { say: BOOKING_REQUEST, get: 'A card to confirm' },
              ].map(({ say, get }) => (
                <li key={say} className="border-b border-tm-line">
                  <button
                    type="button"
                    onClick={() => chat.current?.open({ send: say })}
                    className="group flex w-full flex-col gap-0.5 py-3.5 text-left sm:flex-row sm:items-center sm:justify-between sm:gap-4"
                  >
                    <span className="font-semibold group-hover:text-tm-accent">“{say}”</span>
                    <span className="flex shrink-0 items-center gap-1.5 text-sm text-tm-muted">
                      {get}
                      <ArrowRight
                        className="h-4 w-4 text-tm-accent transition-transform group-hover:translate-x-1"
                        aria-hidden="true"
                      />
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>

          <FieldPlot />
        </section>

        <section id="contests" aria-labelledby="contests-title" className="bg-tm-mist">
          <div className="mx-auto grid max-w-6xl gap-10 px-5 py-16 sm:px-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,7fr)] lg:gap-14 lg:py-24">
            <div>
              <h2 id="contests-title" className="text-3xl font-extrabold tracking-tight sm:text-4xl">
                Today’s match
              </h2>
              {match ? (
                <>
                  <p className="mt-6 text-5xl font-extrabold tracking-[-0.03em]">
                    {match.home_team} <span className="text-tm-muted">v</span> {match.away_team}
                  </p>
                  <p className="mt-2 font-semibold">{match.series}</p>
                  <p className="text-tm-muted">
                    {match.format} at {match.pitch_report.venue}, {match.pitch_report.city}
                  </p>

                  <dl className="mt-8 grid grid-cols-2 gap-6 border-t border-tm-line pt-6">
                    <div>
                      <dt className="text-sm text-tm-muted">Teams lock in</dt>
                      <dd className="mt-1 text-3xl font-bold tabular-nums">
                        {lockSeconds === null
                          ? '…'
                          : lockSeconds > 0
                            ? countdown(lockSeconds)
                            : 'Locked'}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-sm text-tm-muted">
                        {state.user.name}’s demo wallet
                      </dt>
                      <dd className="mt-1 text-3xl font-bold tabular-nums" aria-live="polite">
                        {money(state.user.wallet_balance)}
                      </dd>
                    </div>
                  </dl>
                  <p className="mt-5 text-sm text-tm-muted">{match.toss_status}</p>

                  {entries.length > 0 && (
                    <div className="mt-6 border-t border-tm-line pt-5" aria-live="polite">
                      <h3 className="text-sm font-bold">Your entries</h3>
                      <ul className="mt-2 space-y-1.5 text-sm">
                        {entries.map((entry) => (
                          <li key={entry.entry_id} className="flex justify-between gap-3">
                            <span>{entry.contest_name}</span>
                            <span className="font-semibold tabular-nums">
                              {feeLabel(entry.entry_fee)}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </>
              ) : (
                loading && (
                  <div aria-hidden="true" className="mt-6 animate-pulse space-y-3">
                    <div className="h-12 w-52 rounded-lg bg-tm-line" />
                    <div className="h-4 w-64 rounded bg-tm-line" />
                    <div className="h-20 w-full rounded-lg bg-tm-line" />
                  </div>
                )
              )}
            </div>

            <div>
              {!session && (
                <p
                  role="status"
                  className="mb-4 rounded-2xl bg-tm-mist px-5 py-4 text-sm font-semibold text-tm-muted"
                >
                  Log in to see live match data. Ask the chat a question and it will prompt you.
                </p>
              )}
              {error && (
                <div
                  role="alert"
                  className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-tm-bad-soft px-5 py-4 text-tm-bad"
                >
                  <p>
                    <span className="font-bold">{error}</span> Check that the backend is running,
                    then try again.
                  </p>
                  <button
                    type="button"
                    onClick={() => void refresh()}
                    className="h-10 rounded-full border border-tm-bad px-4 text-sm font-bold"
                  >
                    Try again
                  </button>
                </div>
              )}

              {state ? (
                <div className="rounded-3xl bg-white px-5 sm:px-8">
                  {state.contests.length > 0 ? (
                    <ul className="divide-y divide-tm-line">
                      {state.contests.map((contest) => (
                        <ContestRow
                          key={contest.id}
                          contest={contest}
                          entries={entries}
                          locked={lockSeconds === 0}
                          onBook={(c) => chat.current?.open({ draft: bookingPrompt(c) })}
                        />
                      ))}
                    </ul>
                  ) : (
                    <p className="py-10 text-tm-muted">No contests are open for this match.</p>
                  )}
                </div>
              ) : (
                loading && (
                  <div role="status" className="animate-pulse space-y-3">
                    <span className="sr-only">Loading contests</span>
                    {[0, 1, 2, 3].map((i) => (
                      <div key={i} className="h-24 rounded-2xl bg-white" />
                    ))}
                  </div>
                )
              )}
            </div>
          </div>
        </section>

        <section
          id="how"
          aria-labelledby="how-title"
          className="mx-auto max-w-6xl px-5 py-20 sm:px-8 lg:py-28"
        >
          <h2 id="how-title" className="max-w-xl text-3xl font-extrabold tracking-tight sm:text-4xl">
            It answers, books and keeps watch.
          </h2>
          <div className="mt-12 grid gap-14 lg:grid-cols-3 lg:gap-12">
            <article className="flex flex-col">
              <h3 className="text-xl font-bold">Answers with sources</h3>
              <p className="mt-2 text-tm-muted">
                Rules questions are answered from the policy text, with the section named.
              </p>
              <div className="mt-6 space-y-2 border-t border-tm-ink pt-5 text-sm">
                <p className="ml-auto w-fit max-w-[90%] rounded-2xl rounded-br-md bg-tm-accent px-3.5 py-2 text-white">
                  {RULE_QUESTION}
                </p>
                <p className="pt-1">+12 points for every completed maiden over.</p>
                <p className="w-fit rounded bg-tm-accent-soft px-1.5 py-0.5 text-xs font-medium text-tm-accent-deep">
                  Bowling Points and Maiden Over Bonus
                </p>
              </div>
            </article>

            <article className="flex flex-col">
              <h3 className="text-xl font-bold">Books for you, you confirm</h3>
              <p className="mt-2 text-tm-muted">
                It picks the contest and runs the checks. The entry is written only when you
                confirm.
              </p>
              <ol className="mt-6 border-t border-tm-ink text-sm">
                {[
                  'You say which contest, in your own words',
                  'Code checks KYC, state, wallet, spots and lock time',
                  'You tap Confirm, or Cancel',
                ].map((step, i) => (
                  <li key={step} className="flex gap-3 border-b border-tm-line py-3">
                    <span className="font-bold tabular-nums text-tm-accent">{i + 1}</span>
                    {step}
                  </li>
                ))}
              </ol>
            </article>

            <article className="flex flex-col">
              <h3 className="text-xl font-bold">Watches the toss</h3>
              <p className="mt-2 text-tm-muted">
                If a player in your XI is ruled out, it proposes a replacement that fits your
                credits. You approve the swap.
              </p>
              <div className="mt-6 border-t border-tm-ink pt-5 text-sm">
                <p className="flex flex-wrap items-center gap-2 font-semibold">
                  <span className="rounded-lg bg-tm-bad-soft px-3 py-1.5 text-tm-bad">
                    Ruled out
                  </span>
                  <ArrowRight className="h-4 w-4 text-tm-muted" aria-label="replaced by" />
                  <span className="rounded-lg bg-tm-accent-soft px-3 py-1.5 text-tm-accent-deep">
                    Confirmed replacement
                  </span>
                </p>
                <a
                  href="/dashboard"
                  className="mt-4 inline-flex items-center gap-1 font-bold text-tm-accent hover:underline"
                >
                  Simulate a toss on the dashboard
                  <ArrowUpRight className="h-4 w-4" aria-hidden="true" />
                </a>
              </div>
            </article>
          </div>
        </section>

        <section
          aria-labelledby="faq-title"
          className="mx-auto grid max-w-6xl gap-8 px-5 pb-24 sm:px-8 lg:grid-cols-[minmax(0,4fr)_minmax(0,7fr)] lg:gap-14"
        >
          <h2 id="faq-title" className="text-3xl font-extrabold tracking-tight sm:text-4xl">
            Questions
          </h2>
          <div className="border-t border-tm-line">
            {FAQ.map(({ q, a }) => (
              <details key={q} className="group border-b border-tm-line">
                <summary className="flex cursor-pointer items-center justify-between gap-4 py-5 text-lg font-semibold hover:text-tm-accent">
                  {q}
                  <Plus
                    className="h-5 w-5 shrink-0 text-tm-accent transition-transform group-open:rotate-45"
                    aria-hidden="true"
                  />
                </summary>
                <p className="max-w-[65ch] pb-5 text-tm-muted">{a}</p>
              </details>
            ))}
          </div>
        </section>
      </main>

      <footer className="border-t border-tm-line">
        <div className="mx-auto max-w-6xl px-5 pb-28 pt-10 text-sm text-tm-muted sm:px-8">
          <p className="mb-2 max-w-[70ch]">
            Demo only. All match data, contests and policies are synthetic. Not legal, tax or
            financial advice.
          </p>
          <ComplianceFooter config={compliance} />
          <div className="mt-6 flex flex-wrap items-center gap-x-6 gap-y-2">
            <span className="font-bold text-tm-ink">Twelfthman</span>
            <a href="/dashboard" className="hover:text-tm-ink">
              Open dashboard
            </a>
            <button
              type="button"
              onClick={() => void resetDemo()}
              disabled={resetting}
              className="underline underline-offset-4 hover:text-tm-ink disabled:opacity-60"
            >
              {resetting ? 'Resetting…' : 'Reset demo'}
            </button>
            <span role="status">{resetNote}</span>
          </div>
        </div>
      </footer>

      <ChatWidget ref={chat} matchDay={matchDay} />
    </div>
    </AgeGate>
  )
}
