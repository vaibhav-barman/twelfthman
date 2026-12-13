import { ChevronRight, Cpu, FileText, GitBranch, Search } from 'lucide-react'
import type { RagTrace } from '../types'

interface GroundingTraceProps {
  trace: RagTrace
}

export function GroundingTrace({ trace }: GroundingTraceProps) {
  return (
    <details className="group mt-2.5 rounded-lg border border-slate-800 bg-[#0B1120] text-xs">
      <summary className="flex cursor-pointer items-center justify-between gap-2 px-3 py-2 text-[11px] font-medium text-slate-300 transition-colors hover:text-slate-100">
        <span className="inline-flex items-center gap-1.5">
          <ChevronRight
            className="h-3.5 w-3.5 text-slate-400 transition-transform duration-150 group-open:rotate-90"
            aria-hidden="true"
          />
          View Grounding &amp; Router Trace
        </span>
        <span className="font-mono text-[10px] text-emerald-400">
          {trace.intent_mode} · {trace.citations.length} cited
        </span>
      </summary>

      <div className="space-y-2.5 border-t border-slate-800/90 px-3 py-2.5 text-[11px] text-slate-300">
        {/* Intent Mode & Router */}
        <div className="flex flex-wrap items-center gap-1.5">
          <GitBranch className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
          <span className="font-semibold text-slate-200">Router:</span>
          <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
            {trace.intent_mode}
          </span>
          <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
            {trace.intent_subtype}
          </span>
          <span className="font-mono text-[10px] text-slate-400">via {trace.router_provider}</span>
        </div>
        {trace.router_rationale && (
          <p className="text-[11px] text-slate-400">{trace.router_rationale}</p>
        )}

        {/* Sub-Queries */}
        {trace.sub_queries.length > 0 && (
          <div>
            <div className="mb-1 flex items-center gap-1.5 font-semibold text-slate-200">
              <Search className="h-3 w-3 text-sky-400" aria-hidden="true" />
              Sub-Queries ({trace.sub_queries.length})
            </div>
            <ul className="space-y-1 pl-4 text-slate-300 list-disc">
              {trace.sub_queries.map((sq, idx) => (
                <li key={idx} className="font-mono text-[10.5px]">
                  {sq}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Cited Policy / Stats Sections */}
        {trace.citations.length > 0 && (
          <div>
            <div className="mb-1 flex items-center gap-1.5 font-semibold text-slate-200">
              <FileText className="h-3 w-3 text-emerald-400" aria-hidden="true" />
              Cited Sections (Top-{trace.citations.length})
            </div>
            <ul className="space-y-1.5">
              {trace.citations.map((c) => (
                <li
                  key={c.chunk_id}
                  className="rounded-md border border-slate-800/90 bg-[#10182A] px-2.5 py-1.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-1">
                    <span className="font-semibold text-emerald-300">{c.section_title}</span>
                    <span className="font-mono text-[10px] text-slate-400 tabular-nums">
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
        <div className="flex flex-wrap items-center justify-between gap-1.5 border-t border-slate-800/80 pt-2">
          <span className="inline-flex items-center gap-1.5">
            <Cpu className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
            <span className="text-slate-400">Answered by:</span>
            <span className="font-mono font-semibold text-slate-100">
              {trace.provider_used} ({trace.model_used})
            </span>
          </span>
          {trace.fallbacks_tried.length > 0 && (
            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
              {trace.fallbacks_tried.length} fallback
              {trace.fallbacks_tried.length > 1 ? 's' : ''} triggered
            </span>
          )}
        </div>
      </div>
    </details>
  )
}
