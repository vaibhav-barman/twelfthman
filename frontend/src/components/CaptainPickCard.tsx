import type { CaptainCandidate, CaptainPickResult } from '../types'

function PickRow({ c, badge, label }: { c: CaptainCandidate; badge: string; label: string }) {
  return (
    <div className="flex min-h-11 items-center gap-2.5 rounded-xl bg-tm-accent-soft px-3 py-2">
      <span
        aria-label={label}
        className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-tm-accent text-xs font-bold text-white"
      >
        {badge}
      </span>
      <div className="min-w-0 flex-1">
        <p className="break-words font-bold">{c.name}</p>
        <p className="text-xs text-tm-muted">
          {c.team} · {c.role}
        </p>
      </div>
      <span className="text-sm font-bold">{c.score.toFixed(1)}</span>
    </div>
  )
}

export function CaptainPickCard({ pick }: { pick: CaptainPickResult }) {
  return (
    <div
      role="region"
      aria-label="Captain pick advice"
      className="rounded-2xl border border-tm-accent bg-white p-3.5 text-[13px]"
    >
      <h3 className="text-[15px] font-bold">Captain picks</h3>
      <div className="mt-2.5 space-y-2">
        <PickRow c={pick.captain} badge="C" label="Captain" />
        <PickRow c={pick.vice_captain} badge="VC" label="Vice-captain" />
      </div>
      <p className="mt-2.5 leading-relaxed text-tm-muted">{pick.rationale}</p>
      {pick.candidates.length > 0 && (
        <div className="mt-2.5">
          <p className="text-xs font-bold">Other candidates</p>
          <ul className="mt-1 divide-y divide-tm-mist">
            {pick.candidates.map((c) => (
              <li key={c.player_id} className="flex items-center justify-between gap-2 py-1.5">
                <span className="min-w-0 break-words">
                  {c.name} <span className="text-xs text-tm-muted">{c.team} · {c.role}</span>
                </span>
                <span className="font-semibold">{c.score.toFixed(1)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="mt-3 rounded-lg bg-tm-mist px-3 py-2 text-xs text-tm-muted">
        Advice only — set your captain in your fantasy app. TwelfthMan never changes your lineup
        without your approval.
      </p>
    </div>
  )
}
