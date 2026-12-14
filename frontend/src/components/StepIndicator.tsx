import { Check } from 'lucide-react'
import type { StreamStepEvent } from '../types'

interface StepIndicatorProps {
  steps: StreamStepEvent[]
  currentStep: StreamStepEvent | null
  loading: boolean
}

export function StepIndicator({ steps, currentStep, loading }: StepIndicatorProps) {
  if (!loading && steps.length === 0) return null

  const completed = currentStep
    ? steps.filter((s, i) => !(i === steps.length - 1 && s === currentStep))
    : steps

  return (
    <div role="status" aria-live="polite" className="text-tm-muted">
      {loading && (
        <p className="flex items-center gap-2">
          <span
            aria-hidden="true"
            className="h-2 w-2 shrink-0 rounded-full bg-tm-accent motion-safe:animate-pulse"
          />
          <span>{currentStep?.label ?? 'Working on it…'}</span>
        </p>
      )}
      {completed.length > 0 && (
        <ul aria-label="Completed steps" className="mt-1 space-y-0.5 text-xs">
          {completed.map((s, i) => (
            <li key={`${s.step}-${i}`} className="flex items-center gap-1.5">
              <Check className="h-3 w-3 shrink-0 text-tm-ok" aria-hidden="true" />
              {s.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
