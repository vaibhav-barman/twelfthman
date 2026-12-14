import { ArrowLeft, LogOut, RotateCcw, ShieldCheck, Zap } from 'lucide-react'
import { clearSession } from '../auth'
import { money } from '../landing/format'
import { Mark } from '../landing/Mark'
import { InstallButton } from './InstallButton'
import type { UserProfile } from '../types'

interface HeaderProps {
  user: UserProfile | null
  isSimulating: boolean
  isResetting: boolean
  hasAlert: boolean
  onSimulateToss: () => void
  onReset: () => void
}

export function Header({
  user,
  isSimulating,
  isResetting,
  hasAlert,
  onSimulateToss,
  onReset,
}: HeaderProps) {
  return (
    <header className="top-0 z-30 lg:sticky border-b border-tm-line bg-white">
      <div className="mx-auto flex max-w-[1640px] flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 py-4 sm:px-8">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <a href="/" className="flex items-center gap-2 text-lg font-extrabold tracking-tight">
            <Mark className="h-7 w-7 text-tm-accent" />
            Twelfthman
          </a>
          <h1 className="border-l border-tm-line pl-4 text-sm font-semibold text-tm-muted">
            Match-day dashboard
          </h1>
          <a
            href="/"
            className="flex min-h-11 items-center gap-1 text-sm font-semibold hover:text-tm-accent"
          >
            <ArrowLeft className="h-4 w-4" aria-hidden="true" />
            Home
          </a>
        </div>

        <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
          {user && (
            <dl
              className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm"
              aria-label="User verification and wallet status"
            >
              <div>
                <dt className="sr-only">State</dt>
                <dd className="font-semibold">{user.state_name}</dd>
              </div>
              <div>
                <dt className="sr-only">Verification</dt>
                <dd
                  className={`flex items-center gap-1 font-semibold ${
                    user.kyc_verified ? 'text-tm-ok' : 'text-tm-warn'
                  }`}
                >
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                  {user.kyc_verified ? 'KYC verified' : 'KYC pending'}
                </dd>
              </div>
              <div className="flex items-baseline gap-1.5">
                <dt className="text-tm-muted">Demo wallet</dt>
                <dd className="text-base font-bold" aria-live="polite">
                  {money(user.wallet_balance)}
                </dd>
              </div>
            </dl>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <InstallButton />
            <button
              type="button"
              onClick={onSimulateToss}
              disabled={isSimulating || isResetting}
              className={`inline-flex h-11 items-center gap-2 whitespace-nowrap rounded-full border border-tm-accent px-4 sm:px-5 text-sm font-bold transition-colors disabled:cursor-not-allowed disabled:opacity-55 ${
                hasAlert
                  ? 'text-tm-accent hover:bg-tm-accent-soft'
                  : 'bg-tm-accent text-white hover:bg-tm-accent-deep'
              }`}
            >
              <Zap className="h-4 w-4" aria-hidden="true" />
              {isSimulating ? 'Sending toss update…' : 'Simulate toss update'}
            </button>

            <button
              type="button"
              onClick={onReset}
              disabled={isResetting || isSimulating}
              className="inline-flex h-11 items-center gap-2 whitespace-nowrap rounded-full px-3 text-sm font-semibold text-tm-muted sm:px-4 transition-colors hover:bg-tm-mist hover:text-tm-ink disabled:cursor-not-allowed disabled:opacity-55"
            >
              <RotateCcw
                className={`h-4 w-4 ${isResetting ? 'animate-spin' : ''}`}
                aria-hidden="true"
              />
              Reset demo
            </button>

            <button
              type="button"
              onClick={clearSession}
              className="inline-flex h-11 items-center gap-2 whitespace-nowrap rounded-full px-3 text-sm font-semibold text-tm-muted sm:px-4 transition-colors hover:bg-tm-mist hover:text-tm-ink"
            >
              <LogOut className="h-4 w-4" aria-hidden="true" />
              Log out
            </button>
          </div>
        </div>
      </div>
    </header>
  )
}
