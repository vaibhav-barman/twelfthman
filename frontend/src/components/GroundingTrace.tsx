import { ChevronRight, Cpu, FileText, GitBranch, Search } from 'lucide-react'
import type { RagTrace } from '../types'

interface GroundingTraceProps {
  trace: RagTrace
}

export function GroundingTrace({ trace }: GroundingTraceProps) {
  return (
    <details className="group mt-2.5 rounded-xl border border-tm-line text-xs">
      <summary className="flex cursor-pointer items-center justify-between gap-2 px-3 py-2 font-semibold transition-colors hover:text-tm-accent">
        <span className="inline-flex items-center gap-1.5">
          <ChevronRight
            className="h-3.5 w-3.5 text-tm-muted transition-transform duration-150 group-open:rotate-90"
            aria-hidden="true"
          />
          View Grounding &amp; Router Trace
        </span>
        <span className="font-medium text-tm-muted">
          {trace.intent_mode} · {trace.citations.length} cited
        </span>
      </summary>

      <div className="space-y-2.5 border-t border-tm-line px-3 py-2.5">
        {/* Intent Mode & Router */}
        <div className="flex flex-wrap items-center gap-1.5">
          <GitBranch className="h-3.5 w-3.5 text-tm-accent" aria-hidden="true" />
          <span className="font-semibold text-tm-ink">Router:</span>
          <span className="rounded bg-tm-accent-soft px-1.5 py-0.5 font-medium text-tm-accent-deep">
            {trace.intent_mode}
          </span>
          <span className="rounded bg-tm-mist px-1.5 py-0.5 font-medium">
            {trace.intent_subtype}
          </span>
          <span className="text-xs text-tm-muted">via {trace.router_provider}</span>
        </div>
        {trace.router_rationale && (
          <p className="text-xs text-tm-muted">{trace.router_rationale}</p>
        )}

        {/* Sub-Queries */}
        {trace.sub_queries.length > 0 && (
          <div>
            <div className="mb-1 flex items-center gap-1.5 font-semibold text-tm-ink">
              <Search className="h-3 w-3 text-tm-accent" aria-hidden="true" />
              Sub-Queries ({trace.sub_queries.length})
            </div>
            <ul className="space-y-1 pl-4 text-tm-ink list-disc">
              {trace.sub_queries.map((sq, idx) => (
                <li key={idx} className="text-xs">
                  {sq}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Cited Policy / Stats Sections */}
        {trace.citations.length > 0 && (
          <div>
            <div className="mb-1 flex items-center gap-1.5 font-semibold text-tm-ink">
              <FileText className="h-3 w-3 text-tm-accent" aria-hidden="true" />
              Cited Sections (Top-{trace.citations.length})
            </div>
            <ul className="space-y-1.5">
              {trace.citations.map((c) => (
                <li
                  key={c.chunk_id}
                  className="rounded-lg bg-tm-mist px-2.5 py-1.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1">
                    <span className="font-semibold text-tm-accent-deep">{c.section_title}</span>
                    <span className="text-xs text-tm-muted tabular-nums">
                      {c.source_file} · RRF {c.rrf_score.toFixed(4)}
                      {c.rerank_score !== null ? ` · Rerank ${c.rerank_score.toFixed(1)}/10` : ''}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Provider & Fallback Telemetry */}
        <div className="flex flex-wrap items-center justify-between gap-1.5 border-t border-tm-line pt-2">
          <span className="inline-flex items-center gap-1.5">
            <Cpu className="h-3.5 w-3.5 text-tm-accent" aria-hidden="true" />
            <span className="text-tm-muted">Answered by:</span>
            <span className="font-semibold text-tm-ink">
              {trace.provider_used} ({trace.model_used})
            </span>
          </span>
          {trace.fallbacks_tried.length > 0 && (
            <span className="rounded bg-tm-warn-soft px-1.5 py-0.5 font-medium text-tm-warn">
              {trace.fallbacks_tried.length} fallback
              {trace.fallbacks_tried.length > 1 ? 's' : ''} triggered
            </span>
          )}
        </div>
      </div>
    </details>
  )
}
