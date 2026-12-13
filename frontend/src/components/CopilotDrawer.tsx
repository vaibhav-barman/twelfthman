import { useEffect, useRef, useState } from 'react'
import { Bot, Cpu, Lock, Send, ShieldAlert } from 'lucide-react'
import type {
  BookingProposal,
  ChatMessage,
  LlmHealthResponse,
  ModeBadge,
  SwapProposal,
} from '../types'
import { BookingProposalCard } from './BookingProposalCard'
import { GroundingTrace } from './GroundingTrace'
import { SwapProposalCard } from './SwapProposalCard'

export const DEMO_CHIPS = [
  'Does swapping now affect my Head-to-Head entry, and can I withdraw in Texas?',
  'What are the fantasy points for a maiden over and captain?',
  'Who is a safe backup batter under 9.0 credits?',
  'Swap out my injured batter for the top recommended replacement',
] as const

interface CopilotDrawerProps {
  modeBadge: ModeBadge
  pendingProposal: SwapProposal | null
  pendingBooking: BookingProposal | null
  messages: (ChatMessage & { isError?: boolean })[]
  llmHealth: LlmHealthResponse | null
  isSending: boolean
  isApproving: boolean
  bookingBusy: 'confirm' | 'cancel' | null
  onSendMessage: (message: string) => void
  onApproveSwap: () => void
  onConfirmBooking: () => void
  onCancelBooking: () => void
}

function renderGroundedText(text: string) {
  const parts = text.split(/(\[Source:[^\]]+\])/g)
  return parts.map((part, idx) => {
    if (part.startsWith('[Source:') && part.endsWith(']')) {
      return (
        <span
          key={idx}
          className="mx-0.5 inline-block rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-emerald-300"
        >
          {part}
        </span>
      )
    }
    return <span key={idx}>{part}</span>
  })
}

export function CopilotDrawer({
  modeBadge,
  pendingProposal,
  pendingBooking,
  messages,
  llmHealth,
  isSending,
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
      className="flex h-full min-h-[680px] flex-col gap-3 rounded-2xl border border-slate-800/90 bg-[#10182A] p-4"
    >
      {/* Top Mode Badge + Provider Chip */}
      <div className="flex flex-col gap-2 border-b border-slate-800/80 pb-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            <h2 className="text-sm font-semibold text-slate-100">AI Co-Pilot</h2>
          </div>

          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${
              isActionMode
                ? 'border-amber-500/45 bg-amber-500/15 text-amber-300'
                : 'border-emerald-500/35 bg-emerald-500/15 text-emerald-300'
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

        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <span
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-800 bg-[#0B1120] px-2 py-1 font-mono text-[10.5px] text-slate-300"
            title={
              llmHealth
                ? `Ordered LLM chain: ${llmHealth.primary_order.join(' → ')}`
                : 'Multi-provider LLM fallback chain'
            }
          >
            <Cpu className="h-3 w-3 text-emerald-400" aria-hidden="true" />
            {latestProvider}
          </span>
          {llmHealth && (
            <span className="font-mono text-[10.5px] text-slate-400 tabular-nums">
              {llmHealth.active_count}/4 providers live
            </span>
          )}
        </div>
      </div>

      {/* Pending One-Tap Swap Proposal Card */}
      {pendingProposal && (
        <SwapProposalCard
          proposal={pendingProposal}
          isApproving={isApproving}
          onApprove={onApproveSwap}
        />
      )}

      {/* 4 Clickable Demo Chips */}
      <div>
        <p className="mb-1.5 text-[11px] font-medium text-slate-400">
          Quick Match-Day Prompts
        </p>
        <div className="grid grid-cols-1 gap-1.5">
          {DEMO_CHIPS.map((chip, index) => (
            <button
              key={chip}
              type="button"
              disabled={isSending}
              onClick={() => onSendMessage(chip)}
              className={`rounded-lg border px-2.5 py-2 text-left text-[11.5px] leading-snug transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${
                index === 3
                  ? 'border-amber-500/30 bg-amber-500/10 text-amber-200 hover:border-amber-400/50 hover:bg-amber-500/15'
                  : 'border-slate-800 bg-[#0B1120] text-slate-200 hover:border-emerald-500/40 hover:bg-slate-900'
              }`}
            >
              {chip}
            </button>
          ))}
        </div>
      </div>

      {/* Chat Stream */}
      <div className="flex flex-1 flex-col gap-2.5 overflow-y-auto rounded-xl border border-slate-800/90 bg-[#0B1120] p-3">
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex flex-col ${
              msg.role === 'user' ? 'items-end' : 'items-start'
            }`}
          >
            <div
              className={`max-w-[95%] rounded-xl px-3 py-2.5 text-xs leading-relaxed ${
                msg.role === 'user'
                  ? 'bg-emerald-500/15 text-emerald-50 border border-emerald-500/30'
                  : msg.isError
                    ? 'w-full border border-red-500/45 bg-red-500/10 text-red-200'
                    : msg.role === 'system'
                      ? 'w-full border border-emerald-500/35 bg-emerald-950/35 text-emerald-100'
                      : 'w-full border border-slate-800 bg-[#10182A] text-slate-200'
              }`}
            >
              {msg.role === 'assistant' && msg.rag_trace && (
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1.5 border-b border-slate-800/70 pb-1.5 text-[10px]">
                  <span
                    className={`rounded px-1.5 py-0.5 font-mono font-semibold ${
                      msg.mode === 'ACTION_PROPOSAL'
                        ? 'bg-amber-500/15 text-amber-300'
                        : 'bg-emerald-500/15 text-emerald-300'
                    }`}
                  >
                    {msg.mode === 'ACTION_PROPOSAL' ? 'ACTION PROPOSAL' : 'READ-ONLY Q&A'}
                  </span>
                  <span className="font-mono text-slate-400">
                    {msg.rag_trace.provider_used}
                    {msg.rag_trace.model_used && msg.rag_trace.model_used !== 'none'
                      ? ` · ${msg.rag_trace.model_used}`
                      : ''}
                  </span>
                </div>
              )}

              <div className="whitespace-pre-wrap break-words">
                {msg.role === 'assistant' ? renderGroundedText(msg.text) : msg.text}
              </div>

              {msg.role === 'assistant' && msg.rag_trace && (
                <GroundingTrace trace={msg.rag_trace} />
              )}
            </div>
            <span className="mt-1 px-1 font-mono text-[10px] text-slate-500 tabular-nums">
              {msg.timestamp}
            </span>
          </div>
        ))}

        {isSending && (
          <div className="w-full rounded-xl border border-slate-800 bg-[#10182A] p-3">
            <div className="flex items-center gap-2 text-xs text-slate-300">
              <span className="h-2 w-2 animate-ping rounded-full bg-emerald-400" />
              Routing intent &amp; verifying policy grounding…
            </div>
            <div className="mt-2 space-y-1.5">
              <div className="h-2.5 w-4/5 animate-pulse rounded bg-slate-800" />
              <div className="h-2.5 w-3/5 animate-pulse rounded bg-slate-800" />
            </div>
          </div>
        )}

        {pendingBooking && !isSending && (
          <BookingProposalCard
            proposal={pendingBooking}
            busy={bookingBusy}
            onConfirm={onConfirmBooking}
            onCancel={onCancelBooking}
          />
        )}

        <div ref={bottomRef} />
      </div>

      {/* Message Input */}
      <form onSubmit={handleSubmit} className="flex items-center gap-2">
        <label htmlFor="copilot-input" className="sr-only">
          Ask about rules, state eligibility, scoring, or request a swap
        </label>
        <input
          id="copilot-input"
          type="text"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          disabled={isSending}
          placeholder="Ask scoring/compliance rules or request a swap…"
          className="flex-1 rounded-xl border border-slate-700/90 bg-[#0B1120] px-3.5 py-2.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-emerald-500 focus:outline-none disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={isSending || !draft.trim()}
          aria-label="Send message"
          className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-emerald-500 text-slate-950 transition-colors duration-150 hover:bg-emerald-400 active:bg-emerald-600 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Send className="h-4 w-4" aria-hidden="true" />
        </button>
      </form>
    </aside>
  )
}
