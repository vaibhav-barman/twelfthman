import { useEffect, useState } from 'react'
import { Activity, AlertTriangle, CheckCircle2, CloudRain } from 'lucide-react'
import { countdown } from '../landing/format'
import type { MatchInfo, UserProfile } from '../types'

interface MatchTossCenterProps {
  match: MatchInfo
  user: UserProfile
}

export function MatchTossCenter({ match, user }: MatchTossCenterProps) {
  const [secondsLeft, setSecondsLeft] = useState<number>(match.lock_countdown_seconds)

  useEffect(() => {
    setSecondsLeft(match.lock_countdown_seconds)
  }, [match.lock_countdown_seconds, match.match_id])

  useEffect(() => {
    const timer = window.setInterval(() => {
      setSecondsLeft((prev) => (prev > 0 ? prev - 1 : 0))
    }, 1000)
    return () => window.clearInterval(timer)
  }, [])

  const isTossAlert = match.toss_status.toUpperCase().includes('TOSS ALERT')
  const pitch = match.pitch_report

  return (
    <section aria-label="Match and Toss Center" className="rounded-3xl bg-tm-mist p-5 sm:p-6">
      <h2 className="text-xl font-extrabold tracking-tight">Today’s match</h2>

      <p className="mt-4 text-4xl font-extrabold tracking-[-0.03em]">
        {match.home_team} <span className="text-tm-muted">v</span> {match.away_team}
      </p>
      <p className="mt-2 font-semibold">{match.title}</p>
      <p className="text-sm text-tm-muted">
        {match.series} · {match.format}
      </p>

      <dl className="mt-5 border-t border-tm-line pt-4">
        <dt className="text-sm text-tm-muted">Teams lock in</dt>
        <dd className="mt-0.5 text-3xl font-bold tabular-nums">
          {secondsLeft > 0 ? countdown(secondsLeft) : 'Locked'}
        </dd>
        <dt className="mt-4 text-sm text-tm-muted">Active entry</dt>
        <dd className="font-semibold">{user.active_contest}</dd>
      </dl>

      <div className="mt-5 border-t border-tm-line pt-4">
        <h3 className="text-sm font-bold">Venue pitch report</h3>
        <p className="text-sm text-tm-muted">
          {pitch.venue}, {pitch.city}
        </p>
        <p className="mt-2 flex items-baseline gap-2">
          <span className="text-2xl font-bold">{pitch.avg_first_innings_score}</span>
          <span className="text-sm text-tm-muted">average first innings</span>
        </p>
        <p className="mt-2 text-sm leading-relaxed">{pitch.summary}</p>

        <div className="mt-3 flex justify-between text-xs font-semibold">
          <span>Pace {pitch.pace_wicket_share_pct}%</span>
          <span className="text-tm-muted">Spin {pitch.spin_wicket_share_pct}%</span>
        </div>
        <div aria-hidden="true" className="mt-1 h-1.5 overflow-hidden rounded-full bg-tm-line">
          <div
            className="h-full rounded-full bg-tm-ink"
            style={{ width: `${pitch.pace_wicket_share_pct}%` }}
          />
        </div>

        <p className="mt-3 flex items-start gap-2 text-sm text-tm-muted">
          <CloudRain className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          {pitch.dew_factor}
        </p>
      </div>

      <div className="mt-5 border-t border-tm-line pt-4">
        <div className="flex items-baseline justify-between gap-2">
          <h3 className="text-sm font-bold">Toss status</h3>
          <span className="text-xs text-tm-muted">
            {match.toss_feed.length} events
          </span>
        </div>

        <p
          className={`mt-2 rounded-xl px-3.5 py-2.5 text-sm font-semibold ${
            isTossAlert ? 'bg-tm-bad-soft text-tm-bad' : 'bg-white'
          }`}
          role="status"
          aria-live="polite"
        >
          {match.toss_status}
        </p>

        <ol className="scroll-thin mt-2 max-h-80 divide-y divide-tm-line overflow-y-auto">
          {match.toss_feed.map((item) => {
            const Icon =
              item.severity === 'alert' || item.severity === 'warning'
                ? AlertTriangle
                : item.severity === 'success'
                  ? CheckCircle2
                  : Activity
            const tone = {
              alert: 'text-tm-bad',
              warning: 'text-tm-warn',
              success: 'text-tm-ok',
              info: 'text-tm-muted',
            }[item.severity]

            return (
              <li key={item.id} className="py-3 text-sm leading-snug">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="flex items-center gap-1.5 font-bold">
                    <Icon className={`h-3.5 w-3.5 ${tone}`} aria-hidden="true" />
                    <span className="sr-only">{item.severity}: </span>
                    {item.source}
                  </span>
                  <span className="text-tm-muted">{item.timestamp}</span>
                </div>
                <p className="mt-1">{item.message}</p>
              </li>
            )
          })}
        </ol>
      </div>
    </section>
  )
}
