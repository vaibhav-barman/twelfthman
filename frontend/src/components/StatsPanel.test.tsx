import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { StatsPanel } from './StatsPanel'
import type { MetricsResponse } from '../types'

const fixture: MetricsResponse = {
  window_size: 500,
  requests: 42,
  cache_hits: 10,
  cache_hit_rate: 0.238,
  latency_p50_ms: 850,
  latency_p95_ms: 2400,
  avg_cost_per_query_usd: 0.0012,
  total_cost_usd: 0.0504,
  total_input_tokens: 1000,
  total_output_tokens: 500,
  llm_calls: 60,
  failover_hops: 1,
  model_mix: { 'gemini-flash': 30, 'llama-70b': 12 },
  complexity_mix: {},
  pricing_note: 'Estimates from synthetic pricing table.',
}

afterEach(cleanup)

describe('StatsPanel', () => {
  it('renders formatted values', () => {
    render(<StatsPanel metrics={fixture} />)
    const text = document.body.textContent ?? ''
    expect(text).toContain('42')
    expect(text).toContain('23.8%')
    expect(text).toContain('850 ms')
    expect(text).toContain('2.4 s')
    expect(text).toContain('$0.0012')
    expect(text).toContain('$0.0504')
    expect(text).toContain('gemini-flash')
    expect(text).toContain('llama-70b')
    expect(text).toContain('Estimates from synthetic pricing table.')
  })

  it('handles an empty response', () => {
    render(<StatsPanel metrics={{ ...fixture, requests: 0, model_mix: {} }} />)
    expect(document.body.textContent).toContain('No requests yet')
  })

  it('handles error quietly', () => {
    render(<StatsPanel metrics={null} error />)
    expect(document.body.textContent).toContain('Metrics unavailable')
  })

  it('toggle flips aria-expanded', () => {
    render(<StatsPanel metrics={fixture} />)
    const toggle = screen.getByRole('button', { name: /usage stats/i })
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('true')
    fireEvent.click(toggle)
    expect(toggle.getAttribute('aria-expanded')).toBe('false')
  })

  it('refresh calls onRefresh', () => {
    const onRefresh = vi.fn()
    render(<StatsPanel metrics={fixture} onRefresh={onRefresh} />)
    fireEvent.click(screen.getByRole('button', { name: /refresh/i }))
    expect(onRefresh).toHaveBeenCalledTimes(1)
  })
})
