import { useEffect, useRef, useState } from 'react'
import { ArrowUp, Lock, ShieldAlert } from 'lucide-react'
import type {
  BookingProposal,
  CaptainPickResult,
  ChatMessage,
  LlmHealthResponse,
  ModeBadge,
  StreamStepEvent,
  SwapProposal,
} from '../types'
import { BookingConfirmCard } from '../landing/BookingConfirmCard'
import { RichText } from '../landing/RichText'
import { GroundingTrace } from './GroundingTrace'
import { CaptainPickCard } from './CaptainPickCard'
import { StepIndicator } from './StepIndicator'
import { SwapProposalCard } from './SwapProposalCard'

export const DEMO_CHIPS = [
  'Does swapping now affect my Head-to-Head entry, and can I withdraw in Texas?',
  'What are the fantasy points for a maiden over and captain?',
  'Who is a safe backup batter under 9.0 credits?',
  'Swap out my injured batter for the top recommended replacement',
] as const

export type DrawerMessage = ChatMessage & {
  isError?: boolean
  captain_pick?: CaptainPickResult | null
}

interface CopilotDrawerProps {
  modeBadge: ModeBadge
  pendingProposal: SwapProposal | null
  pendingBooking: BookingProposal | null
  messages: DrawerMessage[]
  llmHealth: LlmHealthResponse | null
  isSending: boolean
  steps?: StreamStepEvent[]
  currentStep?: StreamStepEvent | null
  isApproving: boolean
  bookingBusy: 'confirm' | 'cancel' | null
  onSendMessage: (message: string) => void
  onApproveSwap: () => void
  onConfirmBooking: () => void
  onCancelBooking: () => void
}

export function CopilotDrawer({
  modeBadge,
  pendingProposal,
  pendingBooking,
  messages,
  llmHealth,
  isSending,
  steps = [],
  currentStep = null,
  isApproving,
  bookingBusy,
  onSendMessage,
  onApproveSwap,
  onConfirmBooking,
  onCancelBooking,
}: CopilotDrawerProps) {
  const [draft, setDraft] = useState('')
  const bottomRef = useRef<HTMLDivElement | null>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages.length, isSending, pendingProposal?.proposal_id, pendingBooking?.proposal_id])

  const isActionMode = modeBadge === 'Human-in-the-Loop Action Mode'

  const latestProvider = (() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const trace = messages[i].rag_trace
      if (trace?.provider_used) {
        return trace.model_used && trace.model_used !== 'none'
          ? `${trace.provider_used} · ${trace.model_used}`
          : trace.provider_used
      }
    }
    return llmHealth?.primary_order?.[0] ?? 'Fallback chain loading…'
  })()

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    const trimmed = draft.trim()
    if (!trimmed || isSending) return
    setDraft('')
    onSendMessage(trimmed)
  }

  return (
    <aside
      aria-label="AI Co-Pilot Drawer"
      className="flex h-full max-h-[85dvh] min-h-[480px] w-full flex-col gap-3 overflow-y-auto rounded-t-3xl border border-tm-line bg-white p-4 text-sm md:max-h-none md:min-h-[680px] md:overflow-visible md:rounded-3xl"
    >
      <div
        data-testid="sheet-handle"
        aria-hidden="true"
        className="mx-auto -mt-1 h-1.5 w-10 shrink-0 rounded-full bg-tm-line md:hidden"
      />
      <div className="border-b border-tm-line pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-xl font-extrabold tracking-tight">AI co-pilot</h2>
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-bold ${
              isActionMode ? 'bg-tm-warn-soft text-tm-warn' : 'bg-tm-accent-soft text-tm-accent-deep'
            }`}
          >
            {isActionMode ? (
              <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <Lock className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            {modeBadge}
          </span>
        </div>

        <p className="mt-1 flex flex-wrap items-center justify-between gap-2 text-xs text-tm-muted">
          <span
            title={
              llmHealth
                ? `Ordered LLM chain: ${llmHealth.primary_order.join(' → ')}`
                : 'Multi-provider LLM fallback chain'
            }
          >
            {latestProvider}
          </span>
          {llmHealth && (
            <span className="tabular-nums">{llmHealth.active_count}/4 providers live</span>
          )}
        </p>
      </div>

      {pendingProposal && (
        <SwapProposalCard
          proposal={pendingProposal}
          isApproving={isApproving}
          onApprove={onApproveSwap}
        />
      )}

      <div>
        <p className="mb-1.5 text-xs font-bold">Try one of these</p>
        <ul className="space-y-1.5">
          {DEMO_CHIPS.map((chip) => (
            <li key={chip}>
              <button
                type="button"
                disabled={isSending}
                onClick={() => onSendMessage(chip)}
                className="w-full min-h-11 rounded-xl border border-tm-line px-3.5 py-2 text-left text-[13px] font-medium leading-snug transition-colors hover:border-tm-accent hover:bg-tm-accent-soft disabled:cursor-not-allowed disabled:opacity-50"
              >
                {chip}
              </button>
            </li>
          ))}
        </ul>
      </div>

      <div
        role="log"
        aria-label="Conversation"
        className="scroll-thin flex flex-1 flex-col gap-3 overflow-y-auto border-t border-tm-line pt-3 leading-relaxed"
      >
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex flex-col ${msg.role === 'user' ? 'items-end' : 'items-start'}`}
          >
            <div
              className={
                msg.role === 'user'
                  ? 'max-w-[85%] break-words rounded-2xl rounded-br-md bg-tm-accent px-3.5 py-2 text-white'
                  : msg.isError
                    ? 'w-full rounded-xl bg-tm-bad-soft px-3.5 py-2.5 text-tm-bad'
                    : msg.role === 'system'
                      ? 'w-full rounded-xl bg-tm-mist px-3.5 py-2.5 font-medium'
                      : 'w-full'
              }
            >
              {msg.role === 'assistant' ? (
                <RichText text={msg.text} />
              ) : (
                <div className="whitespace-pre-wrap break-words">{msg.text}</div>
              )}

              {msg.role === 'assistant' && msg.captain_pick && (
                <div className="mt-2">
                  <CaptainPickCard pick={msg.captain_pick} />
                </div>
              )}

              {msg.role === 'assistant' && msg.rag_trace && (
                <GroundingTrace trace={msg.rag_trace} />
              )}
            </div>
            <span className="mt-1 text-[11px] text-tm-muted">{msg.timestamp}</span>
          </div>
        ))}

        {isSending && (
          <StepIndicator steps={steps} currentStep={currentStep} loading />
        )}

        {pendingBooking && !isSending && (
          <BookingConfirmCard
            key={pendingBooking.proposal_id}
            proposal={pendingBooking}
            status="pending"
            busy={bookingBusy}
            error={null}
            onConfirm={onConfirmBooking}
            onCancel={onCancelBooking}
          />
        )}

        <div ref={bottomRef} />
      </div>

      <form onSubmit={handleSubmit} className="flex items-center gap-2 pb-safe-bottom md:pb-0">
        <label htmlFor="copilot-input" className="sr-only">
          Ask about rules, state eligibility, scoring, or request a swap
        </label>
        <input
          id="copilot-input"
          type="text"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          disabled={isSending}
          autoComplete="off"
          placeholder="Ask a rule or request a swap"
          className="h-11 min-w-0 flex-1 rounded-full border border-tm-line bg-tm-mist px-4 text-sm placeholder:text-tm-muted focus:border-tm-accent focus:bg-white disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={isSending || !draft.trim()}
          aria-label="Send message"
          className="flex h-11 min-h-11 w-11 min-w-11 shrink-0 items-center justify-center rounded-full bg-tm-accent text-white transition-colors hover:bg-tm-accent-deep disabled:cursor-not-allowed disabled:opacity-40"
        >
          <ArrowUp className="h-5 w-5" aria-hidden="true" />
        </button>
      </form>
    </aside>
  )
}
