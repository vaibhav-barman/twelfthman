import { useState } from 'react'
import { login } from '../api'
import { Mark } from '../landing/Mark'

const USERS = [
  { id: 'usr_901', blurb: 'Aarav, Texas, age 27 (adult). Full match-day flow: booking and swaps.' },
  { id: 'usr_902', blurb: 'Maya, Massachusetts, age 20. Shows the age rules (MA requires 21).' },
]

interface LoginProps {
  /** Shown above the cards, e.g. why login is needed. */
  message?: string
  onLoggedIn?: () => void
}

export function Login({ message, onLoggedIn }: LoginProps) {
  const [pending, setPending] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const choose = async (userId: string) => {
    setPending(userId)
    setError(null)
    try {
      await login(userId)
      onLoggedIn?.()
    } catch {
      setError('Could not log in. Check that the server is running, then try again.')
    } finally {
      setPending(null)
    }
  }

  return (
    <section aria-labelledby="login-title" className="mx-auto w-full max-w-xl px-5 py-10">
      <div className="mb-6 flex items-center gap-2 text-lg font-extrabold tracking-tight">
        <Mark className="h-7 w-7 text-tm-accent" />
        Twelfthman
      </div>
      <h2 id="login-title" className="text-2xl font-extrabold tracking-tight">
        Choose a demo user
      </h2>
      <p className="mt-2 text-sm text-tm-muted">
        {message ?? 'Log in as a demo user to see live match data. All data is synthetic.'}
      </p>
      {error && (
        <p role="alert" className="mt-4 rounded-2xl bg-tm-bad-soft px-4 py-3 font-semibold text-tm-bad">
          {error}
        </p>
      )}
      <ul className="mt-5 grid gap-3">
        {USERS.map((u) => (
          <li key={u.id}>
            <button
              type="button"
              onClick={() => void choose(u.id)}
              disabled={pending !== null}
              className="min-h-11 w-full rounded-2xl border border-tm-line bg-white px-5 py-4 text-left transition-colors hover:border-tm-accent hover:bg-tm-accent-soft disabled:cursor-not-allowed disabled:opacity-55"
            >
              <span className="block font-bold">{u.id}</span>
              <span className="block text-sm text-tm-muted">
                {pending === u.id ? 'Logging in…' : u.blurb}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}
