import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'

vi.mock('./App', () => ({ default: () => <div>app-body</div> }))
vi.mock('./api', () => ({ login: vi.fn() }))

import DashboardRoute from './dashboardRoute'
import { clearSession, setSession } from './auth'
import { Header } from './components/Header'

const session = () =>
  setSession({
    access_token: 't',
    token_type: 'bearer',
    expires_at: new Date(Date.now() + 3600_000).toISOString(),
    user_id: 'usr_901',
    role: 'user',
  })

afterEach(() => {
  clearSession()
  cleanup()
})

describe('DashboardRoute', () => {
  it('shows Login without a session and the app with one, and returns to Login on logout', () => {
    render(<DashboardRoute />)
    expect(screen.getByRole('button', { name: /usr_901/ })).toBeTruthy()
    act(() => session())
    expect(screen.getByText('app-body')).toBeTruthy()
    act(() => clearSession())
    expect(screen.getByRole('button', { name: /usr_901/ })).toBeTruthy()
  })

  it('Header log out clears the session', () => {
    session()
    render(
      <Header
        user={null}
        isSimulating={false}
        isResetting={false}
        hasAlert={false}
        onSimulateToss={() => {}}
        onReset={() => {}}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: /log out/i }))
    expect(sessionStorage.getItem('twelfthman.session')).toBeNull()
  })
})
