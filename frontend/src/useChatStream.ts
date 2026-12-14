import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, DEMO_USER_ID, api, streamChat } from './api'
import type { ChatResponse, StreamStepEvent } from './types'

const SESSION_KEY = 'twelfthman.session_id'
const SESSION_RE = /^[A-Za-z0-9_-]{8,64}$/

function generateSessionId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  const rand = () => Math.random().toString(36).slice(2, 10).padEnd(8, '0')
  return `s-${Date.now().toString(36)}-${rand()}${rand()}`
}

export function getSessionId(): string {
  try {
    const existing = sessionStorage.getItem(SESSION_KEY)
    if (existing && SESSION_RE.test(existing)) return existing
  } catch {
    // storage unavailable
  }
  const id = generateSessionId()
  try {
    sessionStorage.setItem(SESSION_KEY, id)
  } catch {
    // ignore
  }
  return id
}

export function useChatStream() {
  const [sessionId] = useState(getSessionId)
  const [steps, setSteps] = useState<StreamStepEvent[]>([])
  const [currentStep, setCurrentStep] = useState<StreamStepEvent | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => () => abortRef.current?.abort(), [])

  const reset = useCallback(() => {
    setSteps([])
    setCurrentStep(null)
    setError(null)
  }, [])

  const send = useCallback(
    async (message: string, userId: string = DEMO_USER_ID): Promise<ChatResponse | null> => {
      abortRef.current?.abort()
      const controller = new AbortController()
      abortRef.current = controller
      const isCurrent = () => abortRef.current === controller

      setSteps([])
      setCurrentStep(null)
      setError(null)
      setLoading(true)

      const req = { message, user_id: userId, session_id: sessionId }
      try {
        let res: ChatResponse
        try {
          res = await streamChat(
            req,
            (e) => {
              if (!isCurrent()) return
              setSteps((prev) => [...prev, e])
              setCurrentStep(e)
            },
            controller.signal,
          )
        } catch (err) {
          if (err instanceof ApiError && err.status === 404) {
            res = await api.chat(req)
          } else {
            throw err
          }
        }
        return isCurrent() ? res : null
      } catch (err) {
        if (controller.signal.aborted) return null
        if (isCurrent()) setError(err instanceof Error ? err.message : 'Request failed')
        return null
      } finally {
        if (isCurrent()) {
          setLoading(false)
          setCurrentStep(null)
        }
      }
    },
    [sessionId],
  )

  return { send, steps, currentStep, loading, error, reset, sessionId }
}
