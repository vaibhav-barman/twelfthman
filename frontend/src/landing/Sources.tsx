import { ChevronRight } from 'lucide-react'
import type { RagTrace } from '../types'

export function Sources({ trace }: { trace: RagTrace }) {
  const answeredBy =
    trace.provider_used === 'none'
      ? 'No AI provider used'
      : trace.model_used && trace.model_used !== 'none'
        ? `${trace.provider_used} · ${trace.model_used}`
        : trace.provider_used
  const count = trace.citations.length

  return (
    <details className="group mt-2 text-xs text-tm-muted">
      <summary className="flex cursor-pointer items-center gap-1 rounded py-1 font-medium hover:text-tm-ink">
        <ChevronRight
          className="h-3.5 w-3.5 transition-transform group-open:rotate-90"
          aria-hidden="true"
        />
        {count > 0 ? `${count} source${count > 1 ? 's' : ''}` : 'How this was answered'}
      </summary>
      <div className="mt-1 space-y-2 rounded-xl border border-tm-line bg-white p-3">
        {count > 0 && (
          <ul className="space-y-2">
            {trace.citations.map((c) => (
              <li key={c.chunk_id}>
                <p className="font-semibold text-tm-ink">{c.section_title}</p>
                <p className="line-clamp-3">{c.excerpt.replace(/\*\*|^#+\s*/gm, '')}</p>
                <p className="mt-0.5 text-[11px]">{c.source_file}</p>
              </li>
            ))}
          </ul>
        )}
        <p className={count > 0 ? 'border-t border-tm-line pt-2' : ''}>
          Answered by {answeredBy}
          {trace.fallbacks_tried.length > 0 &&
            ` after ${trace.fallbacks_tried.length} provider fallback${
              trace.fallbacks_tried.length > 1 ? 's' : ''
            }`}
        </p>
      </div>
    </details>
  )
}
