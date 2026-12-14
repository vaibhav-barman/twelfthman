import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { AgeGate, AGE_ATTESTED_KEY } from './AgeGate'

beforeEach(() => {
  const store = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
    clear: () => store.clear(),
  })
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function renderGate() {
  return render(
    <AgeGate minAge={18} helplineLabel="Call 1-800-GAMBLER" helplineUrl="https://example.org/h">
      <p>the app</p>
    </AgeGate>,
  )
}

describe('AgeGate', () => {
  it('blocks the app with an accessible dialog until attested', () => {
    renderGate()
    const dialog = screen.getByRole('dialog')
    expect(dialog.getAttribute('aria-modal')).toBe('true')
    expect(screen.getByRole('heading', { name: /age/i })).toBeTruthy()
    expect(screen.getByText(/still enforces age and region rules at booking/i)).toBeTruthy()
    expect(dialog.contains(document.activeElement)).toBe(true)
    expect(screen.queryByText('the app')).toBeNull()
  })

  it('persists attestation and shows the app', () => {
    renderGate()
    fireEvent.click(screen.getByRole('button', { name: /I am 18 or older/i }))
    expect(localStorage.getItem(AGE_ATTESTED_KEY)).toBeTruthy()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByText('the app')).toBeTruthy()
  })

  it('is skipped when already attested', () => {
    localStorage.setItem(AGE_ATTESTED_KEY, '1')
    renderGate()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByText('the app')).toBeTruthy()
  })

  it('shows a message with the helpline instead of the app when under age', () => {
    renderGate()
    fireEvent.click(screen.getByRole('button', { name: /not old enough/i }))
    expect(screen.queryByText('the app')).toBeNull()
    expect(localStorage.getItem(AGE_ATTESTED_KEY)).toBeNull()
    expect(screen.getByRole('link', { name: /1-800-GAMBLER/ })).toBeTruthy()
  })
})
