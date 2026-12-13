import { useCallback, useEffect, useState } from 'react'
import { AlertCircle } from 'lucide-react'
import { api } from './api'
import { CopilotDrawer } from './components/CopilotDrawer'
import { Header } from './components/Header'
import { MatchTossCenter } from './components/MatchTossCenter'
import { SavedRosterPanel } from './components/SavedRosterPanel'
import type {
  AppStateResponse,
  ChatMessage,
  LlmHealthResponse,
  ModeBadge,
} from './types'

function nowLabel(): string {
  return new Date().toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

function initialWelcomeMessage(): ChatMessage {
  return {
    id: 'welcome-0',
    role: 'assistant',
    text: 'Ready for IND vs AUS match-day ops. Ask about US/Canada withdrawal compliance, T20 scoring rules, or safe backup picks in Read-Only Q&A Mode — or click "Simulate Toss Update" to test the Human-in-the-Loop auto-swap flow.',
    timestamp: nowLabel(),
    mode: 'READ_ONLY_QA',
    mode_badge: 'Read-Only Q&A Mode',
    rag_trace: null,
  }
}

export default function App() {
  const [appState, setAppState] = useState<AppStateResponse | null>(null)
  const [llmHealth, setLlmHealth] = useState<LlmHealthResponse | null>(null)
  const [messages, setMessages] = useState<(ChatMessage & { isError?: boolean })[]>([
    initialWelcomeMessage(),
  ])
  const [bookingBusy, setBookingBusy] = useState<'confirm' | 'cancel' | null>(null)
  const [activeModeBadge, setActiveModeBadge] = useState<ModeBadge>('Read-Only Q&A Mode')
  const [isLoading, setIsLoading] = useState(true)
  const [isSimulating, setIsSimulating] = useState(false)
  const [isApproving, setIsApproving] = useState(false)
  const [isSending, setIsSending] = useState(false)
  const [isResetting, setIsResetting] = useState(false)
  const [errorBanner, setErrorBanner] = useState<string | null>(null)

  const hydrate = useCallback(async () => {
    setErrorBanner(null)
    try {
      const [stateRes, healthRes] = await Promise.all([
        api.getState(),
        api.getLlmHealth(),
      ])
      setAppState(stateRes)
      setLlmHealth(healthRes)
      setActiveModeBadge(stateRes.roster.mode_badge)
    } catch (err) {
      setErrorBanner(
        err instanceof Error
          ? `${err.message} — Make sure the FastAPI backend is running on port 8000.`
          : 'Failed to load match-day state from backend.'
      )
    } finally {
      setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    void hydrate()
  }, [hydrate])

  const handleSimulateToss = async () => {
    setErrorBanner(null)
    setIsSimulating(true)
    try {
      const res = await api.simulateToss()
      setAppState(res.state)
      setActiveModeBadge(res.mode_badge)
      setMessages((prev) => [
        ...prev,
        {
          id: `toss-${Date.now()}`,
          role: 'assistant',
          text: res.answer,
          timestamp: nowLabel(),
          mode: res.mode,
          mode_badge: res.mode_badge,
          rag_trace: res.rag_trace,
        },
      ])
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'Failed to simulate toss update.')
    } finally {
      setIsSimulating(false)
    }
  }

  const handleApproveSwap = async () => {
    if (!appState?.pending_proposal) return
    setErrorBanner(null)
    setIsApproving(true)
    try {
      const res = await api.approveSwap(appState.pending_proposal.proposal_id)
      setAppState(res.state)
      setActiveModeBadge(res.state.roster.mode_badge)
      setMessages((prev) => [
        ...prev,
        {
          id: `confirm-${Date.now()}`,
          role: 'system',
          text: res.confirmation_message,
          timestamp: nowLabel(),
        },
      ])
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'Swap approval failed.')
    } finally {
      setIsApproving(false)
    }
  }

  const handleBooking = async (action: 'confirm' | 'cancel') => {
    const proposalId = appState?.pending_booking?.proposal_id
    if (!proposalId) return
    setErrorBanner(null)
    setBookingBusy(action)
    try {
      const res =
        action === 'confirm'
          ? await api.confirmBooking(proposalId)
          : await api.cancelBooking(proposalId)
      setAppState(res.state)
      setMessages((prev) => [
        ...prev,
        {
          id: `booking-${Date.now()}`,
          role: 'system',
          text: res.confirmation_message,
          timestamp: nowLabel(),
        },
      ])
    } catch (err) {
      const reason = err instanceof Error ? err.message : 'Request failed.'
      setMessages((prev) => [
        ...prev,
        {
          id: `booking-error-${Date.now()}`,
          role: 'system',
          text: `${action === 'confirm' ? 'Not booked' : 'Not cancelled'}. ${reason}`,
          timestamp: nowLabel(),
          isError: true,
        },
      ])
      // Drop the card if the server no longer holds this booking.
      try {
        setAppState(await api.getState())
      } catch {
        // Keep the card so the user can retry once the backend is back.
      }
    } finally {
      setBookingBusy(null)
    }
  }

  const handleSendMessage = async (text: string) => {
    setErrorBanner(null)
    const userMsg: ChatMessage = {
      id: `user-${Date.now()}`,
      role: 'user',
      text,
      timestamp: nowLabel(),
    }
    setMessages((prev) => [...prev, userMsg])
    setIsSending(true)
    try {
      const res = await api.sendChat(text)
      setActiveModeBadge(res.mode_badge)
      setMessages((prev) => [
        ...prev,
        {
          id: `ai-${Date.now()}`,
          role: 'assistant',
          text: res.answer,
          timestamp: nowLabel(),
          mode: res.mode,
          mode_badge: res.mode_badge,
          rag_trace: res.rag_trace,
        },
      ])
      // Refresh authoritative state from backend (ensures any newly staged proposal card renders)
      const freshState = await api.getState()
      setAppState(freshState)
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'Chat request failed.')
    } finally {
      setIsSending(false)
    }
  }

  const handleReset = async () => {
    setErrorBanner(null)
    setIsResetting(true)
    try {
      const fresh = await api.resetDemo()
      setAppState(fresh)
      setActiveModeBadge(fresh.roster.mode_badge)
      setMessages([initialWelcomeMessage()])
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'Failed to reset demo.')
    } finally {
      setIsResetting(false)
    }
  }

  return (
    <div className="flex min-h-screen flex-col bg-[#0B1120] text-slate-100">
      <Header
        user={appState?.user ?? null}
        isSimulating={isSimulating}
        isResetting={isResetting}
        hasAlert={Boolean(appState?.roster.has_unconfirmed_player)}
        onSimulateToss={handleSimulateToss}
        onReset={handleReset}
      />

      {errorBanner && (
        <div
          role="alert"
          className="mx-auto mt-3 flex w-full max-w-[1640px] items-center justify-between gap-3 px-4 lg:px-6"
        >
          <div className="flex w-full items-center gap-2 rounded-xl border border-red-500/45 bg-red-500/10 px-4 py-2.5 text-xs text-red-200">
            <AlertCircle className="h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
            <span>{errorBanner}</span>
          </div>
        </div>
      )}

      <main className="mx-auto flex w-full max-w-[1640px] flex-1 flex-col px-4 py-4 lg:px-6">
        {isLoading || !appState ? (
          <div className="grid flex-1 grid-cols-1 gap-4 xl:grid-cols-[310px_minmax(0,1.15fr)_430px]">
            <div className="h-[680px] animate-pulse rounded-2xl border border-slate-800 bg-[#10182A]" />
            <div className="h-[680px] animate-pulse rounded-2xl border border-slate-800 bg-[#10182A]" />
            <div className="h-[680px] animate-pulse rounded-2xl border border-slate-800 bg-[#10182A]" />
          </div>
        ) : (
          <div className="grid flex-1 grid-cols-1 items-start gap-4 xl:grid-cols-[310px_minmax(0,1.15fr)_430px]">
            <MatchTossCenter match={appState.match} user={appState.user} />
            <SavedRosterPanel
              roster={appState.roster}
              availablePoolCount={appState.available_pool_count}
            />
            <CopilotDrawer
              modeBadge={
                appState.pending_proposal ||
                appState.pending_booking ||
                appState.roster.has_unconfirmed_player
                  ? 'Human-in-the-Loop Action Mode'
                  : activeModeBadge
              }
              pendingProposal={appState.pending_proposal}
              pendingBooking={appState.pending_booking}
              bookingBusy={bookingBusy}
              onConfirmBooking={() => void handleBooking('confirm')}
              onCancelBooking={() => void handleBooking('cancel')}
              messages={messages}
              llmHealth={llmHealth}
              isSending={isSending}
              isApproving={isApproving}
              onSendMessage={handleSendMessage}
              onApproveSwap={handleApproveSwap}
            />
          </div>
        )}
      </main>

      <footer className="mt-auto border-t border-slate-800/80 bg-[#090E1B] px-4 py-3 text-center text-[11.5px] text-slate-400 lg:px-6">
        <p className="font-medium text-slate-300">
          TWELFTHMAN • Event-Driven Pre-Toss Auto-Swap Agent + Compliance-Grounded Hybrid RAG •
          Modular REST Microservice
        </p>
        <p className="mt-0.5 text-[11px] text-slate-500">
          {appState?.demo_notice ??
            'Demo only — all match data, rosters, and US/Canada compliance policies are synthetic. Not legal, tax, or financial advice.'}
        </p>
      </footer>
    </div>
  )
}
