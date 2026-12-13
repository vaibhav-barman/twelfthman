import type { Contest } from '../types'

export function money(value: number): string {
  return `$${value.toLocaleString('en-US', {
    minimumFractionDigits: Number.isInteger(value) ? 0 : 2,
    maximumFractionDigits: 2,
  })}`
}

export function feeLabel(value: number): string {
  return value === 0 ? 'Free' : money(value)
}

export function countdown(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds))
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`
}

export function bookingPrompt(contest: Contest): string {
  if (contest.entry_fee === 0) return `Enter me in the ${contest.name} contest`
  if (contest.name.includes('$')) return `Book me into ${contest.name}`
  return `Book me into the ${money(contest.entry_fee)} ${contest.name}`
}
