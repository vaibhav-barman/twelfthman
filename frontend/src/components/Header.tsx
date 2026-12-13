import { RotateCcw, ShieldCheck, Wallet, Zap } from 'lucide-react'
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
    <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-[#0B1120]/95 backdrop-blur-md">
      <div className="mx-auto flex max-w-[1640px] flex-wrap items-center justify-between gap-3 px-4 py-3 lg:px-6">
        {/* Brand mark & title */}
        <div className="flex items-center gap-3">
          <div
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-emerald-400"
            aria-hidden="true"
          >
            <svg
              viewBox="0 0 28 28"
              fill="none"
              className="h-6 w-6"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M8 6v16M14 5v17M20 6v16" />
              <path d="M6.5 6.5h15" stroke="#F59E0B" strokeWidth="2.2" />
              <circle cx="21.5" cy="19.5" r="3.2" fill="#10B981" stroke="#0B1120" strokeWidth="1.4" />
            </svg>
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-base font-bold tracking-tight text-slate-50 sm:text-lg">
                TWELFTHMAN
              </h1>
              <span className="rounded-full border border-slate-700/80 bg-slate-800/70 px-2 py-0.5 text-[11px] font-medium text-slate-300">
                Demo Only · Not Legal Advice
              </span>
            </div>
            <p className="truncate text-xs text-slate-400">
              Autonomous Fantasy Match-Day Co-Pilot
            </p>
          </div>
        </div>

        {/* User profile pill & Match-Day Controls */}
        <div className="flex flex-wrap items-center gap-2.5">
          {user && (
            <div
              className="flex items-center gap-2 rounded-full border border-slate-800 bg-[#111A2E] px-3.5 py-1.5 text-xs text-slate-200"
              aria-label="User verification and wallet status"
            >
              <span className="font-semibold text-slate-100">{user.state_name}</span>
              <span className="text-slate-600" aria-hidden="true">
                •
              </span>
              <span className="inline-flex items-center gap-1 font-medium text-emerald-400">
                <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                {user.kyc_verified ? 'KYC Verified' : 'KYC Pending'}
              </span>
              <span className="text-slate-600" aria-hidden="true">
                •
              </span>
              <span className="inline-flex items-center gap-1 font-mono font-semibold text-amber-400 tabular-nums">
                <Wallet className="h-3.5 w-3.5" aria-hidden="true" />
                ${user.wallet_balance.toFixed(2)} Wallet
              </span>
            </div>
          )}

          <button
            type="button"
            onClick={onSimulateToss}
            disabled={isSimulating || isResetting}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-60 ${
              hasAlert
                ? 'border border-amber-500/40 bg-amber-500/15 text-amber-300 hover:bg-amber-500/25'
                : 'bg-amber-500 text-slate-950 hover:bg-amber-400 active:bg-amber-600'
            }`}
          >
            <Zap className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
            {isSimulating ? 'Dispatching Webhook…' : 'Simulate Toss Update'}
          </button>

          <button
            type="button"
            onClick={onReset}
            disabled={isResetting || isSimulating}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-[#111A2E] px-3 py-2 text-xs font-medium text-slate-200 transition-colors duration-150 hover:border-slate-600 hover:bg-slate-800 active:bg-slate-900 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <RotateCcw
              className={`h-3.5 w-3.5 ${isResetting ? 'animate-spin' : ''}`}
              aria-hidden="true"
            />
            Reset Demo
          </button>
        </div>
      </div>
    </header>
  )
}
