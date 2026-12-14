import { useCallback, useEffect, useState } from 'react'
import { api, fetchMetrics } from './api'
import { AgeGate } from './components/AgeGate'
import { ComplianceFooter, useComplianceConfig } from './components/ComplianceFooter'
import { DashboardShell } from './components/DashboardShell'
import { CopilotDrawer, type DrawerMessage } from './components/CopilotDrawer'
import { Header } from './components/Header'
import { MatchTossCenter } from './components/MatchTossCenter'
import { SavedRosterPanel } from './components/SavedRosterPanel'
import { StatsPanel } from './components/StatsPanel'
import { useChatStream } from './useChatStream'
import type {
  AppStateResponse,
  ChatMessage,
  LlmHealthResponse,
  MetricsResponse,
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
  const compliance = useComplianceConfig()
  const [appState, setAppState] = useState<AppStateResponse | null>(null)
  const [llmHealth, setLlmHealth] = useState<LlmHealthResponse | null>(null)
  const [messages, setMessages] = useState<DrawerMessage[]>([
    initialWelcomeMessage(),
  ])
  const [bookingBusy, setBookingBusy] = useState<'confirm' | 'cancel' | null>(null)
  const [activeModeBadge, setActiveModeBadge] = useState<ModeBadge>('Read-Only Q&A Mode')
  const [isLoading, setIsLoading] = useState(true)
  const [isSimulating, setIsSimulating] = useState(false)
  const [isApproving, setIsApproving] = useState(false)
  const [isSending, setIsSending] = useState(false)
  const [isResetting, setIsResetting] = useState(false)
  const [metrics, setMetrics] = useState<MetricsResponse | null>(null)
  const [metricsError, setMetricsError] = useState(false)
  const [errorBanner, setErrorBanner] = useState<string | null>(null)
  const chat = useChatStream()
  const chatError = chat.error

  useEffect(() => {
    if (chatError) setErrorBanner(chatError)
  }, [chatError])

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
          ? `${err.message}. Check that the backend is running, then try again.`
          : 'Failed to load match-day state from backend.'
      )
    } finally {
      setIsLoading(false)
    }
  }, [])

  const refreshMetrics = useCallback(async () => {
    try {
      setMetrics(await fetchMetrics())
      setMetricsError(false)
    } catch {
      setMetricsError(true)
    }
  }, [])

  useEffect(() => {
    void hydrate()
    void refreshMetrics()
  }, [hydrate, refreshMetrics])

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
      const res = await chat.send(text)
      // null: aborted/superseded (no state update) or failed (error banner via hook).
      if (!res) return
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
          captain_pick: res.captain_pick ?? null,
        },
      ])
      // Refresh authoritative state from backend (ensures any newly staged proposal card renders)
      const freshState = await api.getState()
      setAppState(freshState)
      void refreshMetrics()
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
    <AgeGate
      minAge={compliance?.default_min_age}
      helplineLabel={compliance?.responsible_gaming.helpline_label}
      helplineUrl={compliance?.responsible_gaming.helpline_url}
    >
    <div className="flex min-h-screen min-w-0 flex-col overflow-x-hidden">
      <Header
        user={appState?.user ?? null}
        isSimulating={isSimulating}
        isResetting={isResetting}
        hasAlert={Boolean(appState?.roster.has_unconfirmed_player)}
        onSimulateToss={handleSimulateToss}
        onReset={handleReset}
      />

      {errorBanner && (
        <div role="alert" className="mx-auto mt-4 w-full max-w-[1640px] px-5 sm:px-8">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-tm-bad-soft px-5 py-4 text-tm-bad">
            <p className="font-semibold">{errorBanner}</p>
            {!appState && (
              <button
                type="button"
                onClick={() => void hydrate()}
                className="h-10 rounded-full border border-tm-bad px-4 text-sm font-bold"
              >
                Try again
              </button>
            )}
          </div>
        </div>
      )}

      <main className="mx-auto flex w-full max-w-[1640px] flex-1 flex-col px-5 py-5 sm:px-8">
        {isLoading || !appState ? (
          isLoading && (
            <div
              role="status"
              className="grid flex-1 animate-pulse grid-cols-1 gap-6 xl:grid-cols-[320px_minmax(0,1fr)_420px]"
            >
              <span className="sr-only">Loading match day</span>
              <div className="h-[680px] rounded-3xl bg-tm-mist" />
              <div className="h-[680px] rounded-3xl bg-tm-mist" />
              <div className="h-[680px] rounded-3xl bg-tm-mist" />
            </div>
          )
        ) : (
          <DashboardShell
            match={
            <div className="flex flex-col gap-6">
              <MatchTossCenter match={appState.match} user={appState.user} />
              <StatsPanel
                metrics={metrics}
                error={metricsError}
                onRefresh={() => void refreshMetrics()}
              />
            </div>
            }
            roster={
            <SavedRosterPanel
              roster={appState.roster}
              availablePoolCount={appState.available_pool_count}
            />
            }
            copilot={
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
              steps={chat.steps}
              currentStep={chat.currentStep}
              isApproving={isApproving}
              onSendMessage={handleSendMessage}
              onApproveSwap={handleApproveSwap}
            />
            }
          />
        )}
      </main>

      <footer className="mt-auto border-t border-tm-line px-5 py-8 text-sm text-tm-muted sm:px-8">
        <div className="mx-auto max-w-[1640px]">
          <p className="mb-2">
            {appState?.demo_notice ??
              'Demo only. All match data, rosters and policies are synthetic. Not legal, tax or financial advice.'}
          </p>
          <ComplianceFooter config={compliance} />
        </div>
      </footer>
    </div>
    </AgeGate>
  )
}
