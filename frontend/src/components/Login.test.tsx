import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

const loginMock = vi.hoisted(() => vi.fn())
vi.mock('../api', () => ({ login: loginMock }))

import { Login } from './Login'

afterEach(() => {
  cleanup()
  loginMock.mockReset()
})

describe('Login', () => {
  it('lists both demo users and no admin option', () => {
    render(<Login />)
    expect(screen.getByRole('button', { name: /usr_901/ })).toBeTruthy()
    const b = screen.getByRole('button', { name: /usr_902/ })
    expect(b.textContent).toMatch(/Massachusetts, age 20/)
    expect(screen.queryByText(/admin/i)).toBeNull()
  })

  it('calls login with the chosen user and reports success', async () => {
    loginMock.mockResolvedValue({})
    const done = vi.fn()
    render(<Login onLoggedIn={done} />)
    fireEvent.click(screen.getByRole('button', { name: /usr_902/ }))
    await waitFor(() => expect(loginMock).toHaveBeenCalledWith('usr_902'))
    await waitFor(() => expect(done).toHaveBeenCalled())
  })

  it('shows an error when login fails', async () => {
    loginMock.mockRejectedValue(new Error('nope'))
    render(<Login />)
    fireEvent.click(screen.getByRole('button', { name: /usr_901/ }))
    await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/could not log in/i))
  })
})
