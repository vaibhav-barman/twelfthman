import { useEffect, useState } from 'react'
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  CloudRain,
  MapPin,
  Radio,
  Trophy,
} from 'lucide-react'
import type { MatchInfo, UserProfile } from '../types'

interface MatchTossCenterProps {
  match: MatchInfo
  user: UserProfile
}

function formatCountdown(totalSeconds: number): string {
  const clamped = Math.max(0, totalSeconds)
  const hrs = Math.floor(clamped / 3600)
  const mins = Math.floor((clamped % 3600) / 60)
  const secs = clamped % 60
  return [hrs, mins, secs].map((n) => String(n).padStart(2, '0')).join(':')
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

  return (
    <section
      aria-label="Match and Toss Center"
      className="flex flex-col gap-4 rounded-2xl border border-slate-800/90 bg-[#10182A] p-4"
    >
      {/* Panel header */}
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-slate-100">Match &amp; Toss Center</h2>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-400">
          <Radio className="h-3 w-3 animate-pulse" aria-hidden="true" />
          Live Feed
        </span>
      </div>

      {/* Match Banner + Countdown */}
      <div className="rounded-xl border border-slate-800 bg-[#0B1120] p-3.5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="rounded-md border border-sky-500/30 bg-sky-500/15 px-2 py-0.5 font-mono text-xs font-bold text-sky-300">
              {match.home_team}
            </span>
            <span className="text-xs font-medium text-slate-500">vs</span>
            <span className="rounded-md border border-amber-500/30 bg-amber-500/15 px-2 py-0.5 font-mono text-xs font-bold text-amber-300">
              {match.away_team}
            </span>
          </div>
          <span className="rounded-md bg-slate-800/90 px-2 py-0.5 font-mono text-[11px] font-medium text-slate-300">
            {match.format}
          </span>
        </div>

        <p className="mt-2 text-sm font-semibold text-slate-100">{match.title}</p>
        <p className="text-xs text-slate-400">{match.series}</p>

        {/* Lock Countdown */}
        <div className="mt-3 flex items-center justify-between rounded-lg border border-amber-500/25 bg-amber-500/10 px-3 py-2">
          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-amber-200">
            <Clock className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
            Lineup Lock
          </span>
          <span className="font-mono text-sm font-bold text-amber-300 tabular-nums">
            {formatCountdown(secondsLeft)} to Lock
          </span>
        </div>

        {/* Active Contest */}
        <div className="mt-2.5 flex items-center justify-between text-xs text-slate-400">
          <span className="inline-flex items-center gap-1.5">
            <Trophy className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
            Active Entry
          </span>
          <span className="font-medium text-slate-200">{user.active_contest}</span>
        </div>
      </div>

      {/* Venue Pitch Report */}
      <div className="rounded-xl border border-slate-800 bg-[#0B1120] p-3.5">
        <div className="flex items-start justify-between gap-2">
          <div>
            <h3 className="text-xs font-semibold text-slate-200">Venue Pitch Report</h3>
            <p className="mt-0.5 inline-flex items-center gap-1 text-xs text-slate-400">
              <MapPin className="h-3 w-3 text-emerald-400" aria-hidden="true" />
              {match.pitch_report.venue}, {match.pitch_report.city}
            </p>
          </div>
          <div className="text-right">
            <span className="block font-mono text-sm font-bold text-emerald-400 tabular-nums">
              {match.pitch_report.avg_first_innings_score}
            </span>
            <span className="text-[11px] text-slate-400">Avg 1st Inn</span>
          </div>
        </div>

        <p className="mt-2.5 text-xs leading-relaxed text-slate-300">
          {match.pitch_report.summary}
        </p>

        {/* Pace vs Spin Split */}
        <div className="mt-3">
          <div className="mb-1 flex items-center justify-between text-[11px] text-slate-400 tabular-nums">
            <span>Pace {match.pitch_report.pace_wicket_share_pct}%</span>
            <span>Spin {match.pitch_report.spin_wicket_share_pct}%</span>
          </div>
          <div className="flex h-2 overflow-hidden rounded-full bg-slate-800">
            <div
              className="bg-emerald-500 transition-all duration-300"
              style={{ width: `${match.pitch_report.pace_wicket_share_pct}%` }}
            />
            <div
              className="bg-amber-500 transition-all duration-300"
              style={{ width: `${match.pitch_report.spin_wicket_share_pct}%` }}
            />
          </div>
        </div>

        <div className="mt-3 flex items-start gap-1.5 rounded-lg border border-slate-800 bg-slate-900/70 px-2.5 py-2 text-[11px] text-slate-300">
          <CloudRain className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-400" aria-hidden="true" />
          <span>{match.pitch_report.dew_factor}</span>
        </div>
      </div>

      {/* Live Toss Status Feed */}
      <div className="flex flex-1 flex-col rounded-xl border border-slate-800 bg-[#0B1120] p-3.5">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-xs font-semibold text-slate-200">Live Toss Status Feed</h3>
          <span className="font-mono text-[11px] text-slate-400 tabular-nums">
            {match.toss_feed.length} events
          </span>
        </div>

        <div
          className={`mt-2.5 rounded-lg border px-2.5 py-2 text-xs font-medium ${
            isTossAlert
              ? 'border-red-500/45 bg-red-500/10 text-red-200'
              : 'border-slate-800 bg-slate-900/70 text-slate-300'
          }`}
          role="status"
          aria-live="polite"
        >
          {match.toss_status}
        </div>

        <ol className="mt-3 flex max-h-[300px] flex-col gap-2 overflow-y-auto pr-1">
          {match.toss_feed.map((item) => {
            const tone =
              item.severity === 'alert'
                ? 'border-red-500/35 bg-red-500/10 text-red-100'
                : item.severity === 'success'
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-100'
                  : item.severity === 'warning'
                    ? 'border-amber-500/30 bg-amber-500/10 text-amber-100'
                    : 'border-slate-800/90 bg-[#10182A] text-slate-300'

            return (
              <li
                key={item.id}
                className={`rounded-lg border px-2.5 py-2 text-xs leading-snug ${tone}`}
              >
                <div className="mb-1 flex items-center justify-between gap-2 text-[11px]">
                  <span className="inline-flex items-center gap-1 font-semibold">
                    {item.severity === 'alert' ? (
                      <AlertTriangle className="h-3 w-3 text-red-400" aria-hidden="true" />
                    ) : item.severity === 'success' ? (
                      <CheckCircle2 className="h-3 w-3 text-emerald-400" aria-hidden="true" />
                    ) : (
                      <Activity className="h-3 w-3 text-slate-400" aria-hidden="true" />
                    )}
                    {item.source}
                  </span>
                  <span className="font-mono text-[10px] opacity-75 tabular-nums">
                    {item.timestamp}
                  </span>
                </div>
                <p className="text-[11.5px] opacity-95">{item.message}</p>
              </li>
            )
          })}
        </ol>
      </div>
    </section>
  )
}
