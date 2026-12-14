import { useState } from 'react'
import { BarChart3, ChevronDown, RefreshCw } from 'lucide-react'
import type { MetricsResponse } from '../types'

interface StatsPanelProps {
  metrics: MetricsResponse | null
  error?: boolean
  onRefresh?: () => void
}

function fmtLatency(ms: number): string {
  if (ms > 1000) return `${(ms / 1000).toFixed(1)} s`
  return `${Math.round(ms)} ms`
}

function fmtUsd(v: number): string {
  if (v === 0) return '$0.00'
  return `$${v.toFixed(Math.abs(v) < 1 ? 4 : 2)}`
}

function fmtPct(rate: number): string {
  return `${(rate * 100).toFixed(1)}%`
}

export function StatsPanel({ metrics, error = false, onRefresh }: StatsPanelProps) {
  const [open, setOpen] = useState(false)
  const unavailable = error || metrics === null
  const hasData = !unavailable && metrics.requests > 0

  const summary = unavailable
    ? 'Metrics unavailable'
    : hasData
      ? `${metrics.requests} requests · ${fmtPct(metrics.cache_hit_rate)} hit · p50 ${fmtLatency(metrics.latency_p50_ms)}`
      : 'No requests yet'

  const mix =
    !unavailable && metrics
      ? Object.entries(metrics.model_mix)
          .sort((a, b) => b[1] - a[1])
          .slice(0, 4)
      : []
  const maxCount = mix.reduce((m, [, c]) => Math.max(m, c), 1)

  const stat = (label: string, value: string) => (
    <div>
      <dt className="text-xs text-tm-muted">{label}</dt>
      <dd className="text-lg font-bold tabular-nums">{value}</dd>
    </div>
  )

  return (
    <section aria-label="Usage stats panel" className="rounded-3xl bg-tm-mist p-4 sm:p-5">
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          aria-expanded={open}
          aria-controls="stats-panel-body"
          aria-label="Usage stats"
          onClick={() => setOpen((v) => !v)}
          className="flex min-h-[44px] min-w-0 flex-1 items-center gap-2 text-left md:pointer-events-none md:min-h-0"
        >
          <BarChart3 className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span className="min-w-0">
            <span className="block text-sm font-bold">Usage</span>
            <span className="block truncate text-xs text-tm-muted md:hidden">{summary}</span>
          </span>
          <ChevronDown
            className={`ml-auto h-4 w-4 shrink-0 transition-transform md:hidden ${open ? 'rotate-180' : ''}`}
            aria-hidden="true"
          />
        </button>
        {onRefresh && (
          <button
            type="button"
            aria-label="Refresh stats"
            onClick={onRefresh}
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-tm-muted hover:bg-tm-line md:h-9 md:w-9"
          >
            <RefreshCw className="h-4 w-4" aria-hidden="true" />
          </button>
        )}
      </div>

      <div id="stats-panel-body" className={`${open ? 'block' : 'hidden'} mt-3 md:block`}>
        {unavailable ? (
          <p className="text-sm text-tm-muted">Metrics unavailable</p>
        ) : !hasData ? (
          <p className="text-sm text-tm-muted">No requests yet</p>
        ) : (
          <>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3 border-t border-tm-line pt-3">
              {stat('Requests', String(metrics.requests))}
              {stat('Cache hit rate', fmtPct(metrics.cache_hit_rate))}
              {stat('Latency p50', fmtLatency(metrics.latency_p50_ms))}
              {stat('Latency p95', fmtLatency(metrics.latency_p95_ms))}
              {stat('Avg cost / query', fmtUsd(metrics.avg_cost_per_query_usd))}
              {stat('Total cost', fmtUsd(metrics.total_cost_usd))}
            </dl>
            {mix.length > 0 && (
              <div className="mt-4 border-t border-tm-line pt-3">
                <h3 className="text-xs font-bold text-tm-muted">Model mix</h3>
                <ul className="mt-2 space-y-1.5">
                  {mix.map(([model, count]) => (
                    <li key={model} className="text-sm">
                      <div className="flex justify-between gap-2">
                        <span className="truncate">{model}</span>
                        <span className="tabular-nums text-tm-muted">{count}</span>
                      </div>
                      <div className="mt-0.5 h-1 rounded-full bg-tm-line">
                        <div
                          className="h-1 rounded-full bg-tm-muted"
                          style={{ width: `${(count / maxCount) * 100}%` }}
                        />
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {metrics.pricing_note && (
              <p className="mt-3 text-xs text-tm-muted">{metrics.pricing_note}</p>
            )}
          </>
        )}
      </div>
    </section>
  )
}
