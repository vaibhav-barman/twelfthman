import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
} from 'react'
import { ArrowUp, CheckCircle2, RotateCcw, X } from 'lucide-react'
import { ApiError, api, isUnreachable } from '../api'
import type { BookingProposal, CaptainPickResult, RagTrace } from '../types'
import { CaptainPickCard } from '../components/CaptainPickCard'
import { StepIndicator } from '../components/StepIndicator'
import { getSession } from '../auth'
import { Login } from '../components/Login'
import { useChatStream } from '../useChatStream'
import { BookingConfirmCard, type CardStatus } from './BookingConfirmCard'
import { Mark } from './Mark'
import { RichText } from './RichText'
import { Sources } from './Sources'
import { UNREACHABLE_MESSAGE, type MatchDay } from './useMatchDay'

export const SUGGESTIONS = [
  'What are points for a maiden over?',
  'Can I withdraw in Texas?',
  'Book me into the $10 head-to-head',
  'Find a cheap contest and enter me',
]

export interface ChatWidgetHandle {
  /** Open the panel. `draft` pre-fills the input; `send` posts the message right away. */
  open: (options?: { draft?: string; send?: string }) => void
  reset: () => void
}

interface Message {
  id: number
  role: 'user' | 'assistant' | 'system'
  text: string
  tone?: 'success' | 'error' | 'info'
  trace?: RagTrace
  booking?: BookingProposal
  captain?: CaptainPickResult
  /** performance.now() when a booking card arrived, to judge whether later state is newer. */
  receivedAt?: number
  /** True when the reply staged a roster swap, which is approved on the dashboard. */
  swapStaged?: boolean
  /** The user message to resend after a failed request. */
  retry?: string
}

const MOBILE_QUERY = '(max-width: 767px)'

function useIsMobile(): boolean {
  const [mobile, setMobile] = useState(() => window.matchMedia(MOBILE_QUERY).matches)
  useEffect(() => {
    const query = window.matchMedia(MOBILE_QUERY)
    const update = () => setMobile(query.matches)
    query.addEventListener('change', update)
    return () => query.removeEventListener('change', update)
  }, [])
  return mobile
}

function errorText(err: unknown): string {
  if (isUnreachable(err)) return UNREACHABLE_MESSAGE
  if (err instanceof ApiError && err.detail) return err.detail
  return err instanceof Error ? err.message : 'Something went wrong.'
}

export const ChatWidget = forwardRef<ChatWidgetHandle, { matchDay: MatchDay }>(
  function ChatWidget({ matchDay }, ref) {
    const { snapshot, health, error: loadError, refresh, apply } = matchDay
    const isMobile = useIsMobile()

    const [isOpen, setIsOpen] = useState(false)
    const [draft, setDraft] = useState('')
    const [messages, setMessages] = useState<Message[]>([])
    const [sending, setSending] = useState(false)
    // Message held back until the visitor logs in.
    const [loginFor, setLoginFor] = useState<string | null>(null)
    const [cardStatus, setCardStatus] = useState<Record<string, CardStatus>>({})
    const [cardErrors, setCardErrors] = useState<Record<string, string>>({})
    const [busy, setBusy] = useState<{ id: string; action: 'confirm' | 'cancel' } | null>(null)
    const [focusRequest, setFocusRequest] = useState(0)
    const stream = useChatStream()
    const streamError = stream.error
    // The user message behind the request in flight, used to offer a retry on failure.
    const inFlightText = useRef<string | null>(null)

    const nextId = useRef(0)
    // Bumped on reset so that replies to earlier requests are dropped.
    const epoch = useRef(0)
    const sendingRef = useRef(false)
    const busyRef = useRef(false)
    const panelRef = useRef<HTMLDivElement>(null)
    const inputRef = useRef<HTMLInputElement>(null)
    const logRef = useRef<HTMLDivElement>(null)
    const launcherRef = useRef<HTMLButtonElement>(null)
    const returnFocus = useRef<HTMLElement | null>(null)
    const wasOpen = useRef(false)

    const lastCard = [...messages].reverse().find((m) => m.booking)

    const push = useCallback((message: Omit<Message, 'id'>) => {
      nextId.current += 1
      const id = nextId.current
      setMessages((prev) => [...prev, { ...message, id }])
    }, [])

    const send = useCallback(
      async (raw: string) => {
        const text = raw.trim()
        if (!text || sendingRef.current) return
        if (!getSession()) {
          setDraft('')
          setLoginFor(text)
          return
        }
        const started = epoch.current
        sendingRef.current = true
        setSending(true)
        setDraft('')
        push({ role: 'user', text })
        try {
          inFlightText.current = text
          const res = await stream.send(text)
          if (started !== epoch.current) return
          // null: failed (reported through stream.error) or superseded.
          if (!res) return
          inFlightText.current = null
          push({
            role: 'assistant',
            text: res.answer,
            trace: res.rag_trace,
            booking: res.booking_proposal ?? undefined,
            captain: res.captain_pick ?? undefined,
            receivedAt: performance.now(),
            swapStaged: Boolean(res.proposal),
          })
          void refresh()
        } catch (err) {
          if (started !== epoch.current) return
          push({ role: 'system', tone: 'error', text: errorText(err), retry: text })
        } finally {
          if (started === epoch.current) {
            sendingRef.current = false
            setSending(false)
          }
        }
      },
      [push, refresh, stream.send],
    )

    useEffect(() => {
      const retry = inFlightText.current
      if (!streamError || retry === null) return
      inFlightText.current = null
      const unreachable = /failed to fetch|networkerror|load failed/i.test(streamError)
      push({
        role: 'system',
        tone: 'error',
        text: unreachable ? UNREACHABLE_MESSAGE : streamError,
        retry,
      })
    }, [streamError, push])

    const act = async (proposalId: string, action: 'confirm' | 'cancel') => {
      if (busyRef.current) return
      const started = epoch.current
      busyRef.current = true
      setBusy({ id: proposalId, action })
      setCardErrors(({ [proposalId]: _cleared, ...rest }) => rest)
      try {
        const res =
          action === 'confirm'
            ? await api.confirmBooking(proposalId)
            : await api.cancelBooking(proposalId)
        if (started !== epoch.current) return
        setCardStatus((prev) => ({
          ...prev,
          [proposalId]: action === 'confirm' ? 'confirmed' : 'cancelled',
        }))
        apply(res.state)
        push({
          role: 'system',
          tone: action === 'confirm' ? 'success' : 'info',
          text: res.confirmation_message,
        })
      } catch (err) {
        if (started !== epoch.current) return
        setCardErrors((prev) => ({ ...prev, [proposalId]: errorText(err) }))
        void refresh()
      } finally {
        if (started === epoch.current) {
          busyRef.current = false
          setBusy(null)
          // The pressed button may be gone or disabled; keep focus inside the panel.
          if (!panelRef.current?.contains(document.activeElement)) panelRef.current?.focus()
        }
      }
    }

    // A card stops being actionable once the server no longer holds it as the pending booking
    // (confirmed elsewhere, reset, or replaced).
    useEffect(() => {
      const proposalId = lastCard?.booking?.proposal_id
      if (!proposalId || !snapshot || busy || cardStatus[proposalId]) return
      if (
        snapshot.requestedAt > (lastCard.receivedAt ?? Infinity) &&
        snapshot.state.pending_booking?.proposal_id !== proposalId
      ) {
        setCardStatus((prev) => ({ ...prev, [proposalId]: 'expired' }))
      }
    }, [snapshot, lastCard, busy, cardStatus])

    const openPanel = useCallback(() => {
      if (!panelRef.current) returnFocus.current = document.activeElement as HTMLElement | null
      setIsOpen(true)
      setFocusRequest((n) => n + 1)
    }, [])

    const close = () => setIsOpen(false)

    useImperativeHandle(
      ref,
      () => ({
        open: (options) => {
          openPanel()
          if (options?.send) void send(options.send)
          else if (options?.draft !== undefined) setDraft(options.draft)
        },
        reset: () => {
          epoch.current += 1
          inFlightText.current = null
          sendingRef.current = false
          busyRef.current = false
          setSending(false)
          setBusy(null)
          setMessages([])
          setCardStatus({})
          setCardErrors({})
          setDraft('')
          setIsOpen(false)
        },
      }),
      [openPanel, send],
    )

    useEffect(() => {
      if (!isOpen) return
      // On phones, focusing the input would open the keyboard over the conversation.
      const target = window.matchMedia(MOBILE_QUERY).matches ? panelRef.current : inputRef.current
      target?.focus()
    }, [isOpen, focusRequest])

    useEffect(() => {
      if (wasOpen.current && !isOpen) {
        const target = returnFocus.current
        if (target?.isConnected && target !== document.body) target.focus({ preventScroll: true })
        else launcherRef.current?.focus({ preventScroll: true })
      }
      wasOpen.current = isOpen
    }, [isOpen])

    useEffect(() => {
      if (!isOpen) return
      const onKey = (e: KeyboardEvent) => {
        if (e.key === 'Escape') setIsOpen(false)
      }
      window.addEventListener('keydown', onKey)
      return () => window.removeEventListener('keydown', onKey)
    }, [isOpen])

    useEffect(() => {
      if (!isOpen || !isMobile) return
      const previous = document.body.style.overflow
      document.body.style.overflow = 'hidden'
      return () => {
        document.body.style.overflow = previous
      }
    }, [isOpen, isMobile])

    // Keep the newest reply in view: long answers from their first line, cards down to Confirm.
    useEffect(() => {
      const log = logRef.current
      if (!log) return
      const rows = log.querySelectorAll<HTMLElement>('[data-message]')
      const row = rows[rows.length - 1]
      const newest = messages[messages.length - 1]
      const bottom = log.scrollHeight - log.clientHeight
      const readFromTop = !sending && newest?.role === 'assistant' && !newest.booking
      log.scrollTop = readFromTop && row ? Math.min(bottom, row.offsetTop - 12) : bottom
    }, [isOpen, messages, sending, cardErrors])

    const trapFocus = (e: ReactKeyboardEvent) => {
      if (!isMobile || e.key !== 'Tab' || !panelRef.current) return
      const items = panelRef.current.querySelectorAll<HTMLElement>(
        'a[href], button:not(:disabled), input:not(:disabled), summary',
      )
      const first = items[0]
      const last = items[items.length - 1]
      if (e.shiftKey && (document.activeElement === first || document.activeElement === panelRef.current)) {
        e.preventDefault()
        last?.focus()
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault()
        first?.focus()
      }
    }

    const submit = (e: FormEvent) => {
      e.preventDefault()
      void send(draft)
    }

    const suggest = (text: string) => {
      void send(text)
      if (!isMobile) inputRef.current?.focus()
    }

    const usedProvider = [...messages]
      .reverse()
      .map((m) => m.trace?.provider_used)
      .find((p) => p && p !== 'none')
    const providerLabel = loadError
      ? 'Offline'
      : (usedProvider ??
        (health?.status === 'degraded_no_llm'
          ? 'Rules only, no AI provider'
          : health?.providers.find((p) => p.active)?.provider))

    return (
      <>
        <button
          ref={launcherRef}
          type="button"
          onClick={openPanel}
          aria-expanded={isOpen}
          aria-haspopup="dialog"
          className={`fixed bottom-4 right-4 z-40 flex h-14 min-h-11 items-center gap-2.5 rounded-full bg-tm-accent pl-4 pr-5 text-[15px] font-bold text-white shadow-[0_10px_30px_-8px_rgba(26,48,184,0.55)] transition-colors hover:bg-tm-accent-deep md:bottom-6 md:right-6 ${
            isOpen ? 'invisible' : ''
          }`}
        >
          <Mark className="h-6 w-6" />
          Ask Twelfthman
        </button>

        {isOpen && (
          <div
            ref={panelRef}
            role="dialog"
            aria-modal={isMobile}
            aria-labelledby="tm-chat-title"
            tabIndex={-1}
            onKeyDown={trapFocus}
            className="chat-enter fixed inset-0 z-50 flex h-[100dvh] flex-col overflow-hidden bg-white outline-none md:inset-auto md:bottom-6 md:right-6 md:h-[min(640px,calc(100dvh-3rem))] md:w-[392px] md:rounded-3xl md:border md:border-tm-line md:shadow-[0_24px_60px_-18px_rgba(14,21,48,0.35)]"
          >
            <header className="flex items-center gap-3 border-b border-tm-line px-4 py-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-tm-accent text-white">
                <Mark className="h-5 w-5" />
              </span>
              <div className="min-w-0 flex-1">
                <h2 id="tm-chat-title" className="text-base font-bold leading-tight">
                  Twelfthman
                </h2>
                <p className="truncate text-xs text-tm-muted">
                  {providerLabel ? (
                    <span title="AI provider answering this chat">{providerLabel}</span>
                  ) : (
                    'Connecting…'
                  )}
                </p>
              </div>
              <button
                type="button"
                onClick={close}
                aria-label="Close chat"
                className="flex h-11 w-11 min-h-11 min-w-11 shrink-0 items-center justify-center rounded-full text-tm-muted transition-colors hover:bg-tm-mist hover:text-tm-ink"
              >
                <X className="h-5 w-5" aria-hidden="true" />
              </button>
            </header>

            {loadError && (
              <div
                role="alert"
                className="flex items-center justify-between gap-3 bg-tm-bad-soft px-4 py-2 text-xs text-tm-bad"
              >
                <span>{loadError}</span>
                <button type="button" onClick={() => void refresh()} className="font-bold underline">
                  Retry
                </button>
              </div>
            )}

            <div
              ref={logRef}
              role="log"
              aria-label="Conversation"
              className="scroll-thin relative flex-1 space-y-3 overflow-y-auto overscroll-contain px-4 py-4 text-sm leading-relaxed"
            >
              {loginFor !== null && (
                <Login
                  message="Log in as a demo user to chat. Your message will be sent right after."
                  onLoggedIn={() => {
                    const pending = loginFor
                    setLoginFor(null)
                    void send(pending)
                  }}
                />
              )}

              {messages.length === 0 && loginFor === null && (
                <div className="flex min-h-full flex-col justify-end gap-4">
                  <div>
                    <p className="text-xl font-bold leading-snug tracking-tight">
                      Ask a question, or tell me to book.
                    </p>
                    <p className="mt-1.5 text-tm-muted">
                      Rules come back with their source. A booking comes back as a card with its
                      checks, and nothing is written until you confirm.
                    </p>
                  </div>
                  <ul className="space-y-2">
                    {SUGGESTIONS.map((s) => (
                      <li key={s}>
                        <button
                          type="button"
                          onClick={() => suggest(s)}
                          className="min-h-11 w-full rounded-xl border border-tm-line px-3.5 py-2.5 text-left font-medium transition-colors hover:border-tm-accent hover:bg-tm-accent-soft"
                        >
                          {s}
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {messages.map((m) => {
                if (m.role === 'user') {
                  return (
                    <div key={m.id} data-message className="flex justify-end">
                      <p className="max-w-[85%] break-words rounded-2xl rounded-br-md bg-tm-accent px-3.5 py-2 text-white">
                        <span className="sr-only">You: </span>
                        {m.text}
                      </p>
                    </div>
                  )
                }
                if (m.role === 'system') {
                  return (
                    <div
                      key={m.id}
                      data-message
                      className={`flex gap-2 rounded-xl px-3.5 py-2.5 ${
                        m.tone === 'error'
                          ? 'bg-tm-bad-soft text-tm-bad'
                          : 'bg-tm-mist font-medium'
                      }`}
                    >
                      {m.tone === 'success' && (
                        <CheckCircle2
                          className="mt-0.5 h-4 w-4 shrink-0 text-tm-ok"
                          aria-hidden="true"
                        />
                      )}
                      <div>
                        <p>{m.text}</p>
                        {m.retry && (
                          <button
                            type="button"
                            disabled={sending}
                            onClick={() => {
                              setMessages((prev) => prev.filter((x) => x.id !== m.id))
                              void send(m.retry!)
                            }}
                            className="mt-1 inline-flex items-center gap-1 font-bold underline disabled:opacity-50"
                          >
                            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                            Try again
                          </button>
                        )}
                      </div>
                    </div>
                  )
                }
                const pid = m.booking?.proposal_id
                return (
                  <div key={m.id} data-message className="space-y-2">
                    <span className="sr-only">Twelfthman: </span>
                    <RichText text={m.text} />
                    {m.booking && pid && (
                      <BookingConfirmCard
                        proposal={m.booking}
                        status={
                          cardStatus[pid] ?? (m.id === lastCard?.id ? 'pending' : 'superseded')
                        }
                        busy={busy?.id === pid ? busy.action : null}
                        error={m.id === lastCard?.id ? (cardErrors[pid] ?? null) : null}
                        onConfirm={() => void act(pid, 'confirm')}
                        onCancel={() => void act(pid, 'cancel')}
                      />
                    )}
                    {m.captain && <CaptainPickCard pick={m.captain} />}
                    {m.swapStaged && (
                      <p className="rounded-xl bg-tm-mist px-3.5 py-2.5">
                        This swap is waiting for your approval.{' '}
                        <a href="/dashboard" className="font-bold text-tm-accent underline">
                          Approve it on the dashboard
                        </a>
                      </p>
                    )}
                    {m.trace && <Sources trace={m.trace} />}
                  </div>
                )
              })}

              {sending && (
                <StepIndicator steps={stream.steps} currentStep={stream.currentStep} loading />
              )}
            </div>

            <div className="border-t border-tm-line px-3 pb-safe-bottom pt-2">
              {messages.length > 0 && (
                <ul className="scroll-thin -mx-3 mb-2 flex gap-2 overflow-x-auto px-3 pb-1">
                  {SUGGESTIONS.map((s) => (
                    <li key={s} className="shrink-0">
                      <button
                        type="button"
                        disabled={sending}
                        onClick={() => suggest(s)}
                        className="min-h-11 rounded-full border border-tm-line px-3 py-1.5 text-xs font-medium transition-colors hover:border-tm-accent hover:bg-tm-accent-soft disabled:opacity-50"
                      >
                        {s}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <form onSubmit={submit} className="flex items-center gap-2">
                <label htmlFor="tm-chat-input" className="sr-only">
                  Message Twelfthman
                </label>
                <input
                  ref={inputRef}
                  id="tm-chat-input"
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  autoComplete="off"
                  placeholder="Ask a rule or book a contest"
                  className="h-11 min-w-0 flex-1 rounded-full border border-tm-line bg-tm-mist px-4 text-base placeholder:text-tm-muted focus:border-tm-accent focus:bg-white sm:text-sm"
                />
                <button
                  type="submit"
                  disabled={sending || !draft.trim()}
                  aria-label="Send message"
                  className="flex h-11 w-11 min-h-11 min-w-11 shrink-0 items-center justify-center rounded-full bg-tm-accent text-white transition-colors hover:bg-tm-accent-deep disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <ArrowUp className="h-5 w-5" aria-hidden="true" />
                </button>
              </form>
              <p className="mt-1.5 text-center text-[11px] text-tm-muted">
                Demo with synthetic data. Not legal advice. 18+.
              </p>
            </div>
          </div>
        )}
      </>
    )
  },
)
