import { Mark } from './Mark'

// Positions are percentages of a square plot, seven fielders evenly set around the pitch.
const FIELDERS = [
  { x: 46, y: 11, label: 'KYC', note: 'ID verified' },
  { x: 73, y: 24, label: 'Wallet', note: 'fee covered' },
  { x: 79.5, y: 53, label: 'Spots', note: 'room left' },
  { x: 61, y: 76, label: 'Lock time', note: 'still open' },
  { x: 31, y: 76, label: 'Entry limit', note: 'under the cap' },
  { x: 12.5, y: 53, label: 'Your XI', note: 'valid team' },
  { x: 19, y: 24, label: 'State', note: 'allowed there' },
]

export function FieldPlot() {
  return (
    <figure className="mx-auto w-full max-w-[520px]">
      <div
        role="img"
        aria-label="A cricket field where seven fielders are the seven checks run on every booking: KYC, state, wallet, spots, lock time, entry limit and your saved XI. Twelfthman waits outside the boundary."
        className="relative aspect-square w-full"
      >
        <svg
          viewBox="0 0 100 100"
          className="absolute inset-0 h-full w-full overflow-visible"
          aria-hidden="true"
          fill="none"
        >
          <circle cx="46" cy="46" r="44" className="fill-tm-mist" />
          <circle
            cx="46"
            cy="46"
            r="44"
            pathLength={1}
            className="plot-line stroke-tm-ink"
            strokeWidth="0.35"
          />
          <ellipse
            cx="46"
            cy="46"
            rx="21"
            ry="25"
            className="stroke-tm-muted"
            strokeWidth="0.25"
            strokeDasharray="0.9 1.4"
          />
          <rect
            x="39.5"
            y="32"
            width="13"
            height="28"
            rx="1.2"
            className="fill-white stroke-tm-line"
            strokeWidth="0.35"
          />
          <path d="M41.5 36.5h9M41.5 55.5h9" className="stroke-tm-muted" strokeWidth="0.3" />
          {/* The twelfth man's run onto the field. */}
          <path
            d="M87 87.5C76 85 62 68 53.5 57"
            className="plot-twelfth stroke-tm-accent"
            strokeWidth="0.5"
            strokeDasharray="1.6 1.4"
          />
          <path
            d="M53.2 60.2l.1-3.6 3.5.6"
            className="plot-twelfth stroke-tm-accent"
            strokeWidth="0.5"
          />
        </svg>

        <div
          aria-hidden="true"
          className="absolute left-[46%] top-[46%] -translate-x-1/2 -translate-y-1/2 text-center leading-tight"
        >
          <span className="block text-[11px] text-tm-muted sm:text-xs">Your</span>
          <span className="block text-base font-bold tabular-nums sm:text-xl">$10</span>
          <span className="block text-[11px] text-tm-muted sm:text-xs">entry</span>
        </div>

        {FIELDERS.map((f, i) => (
          <div
            key={f.label}
            aria-hidden="true"
            className="absolute -translate-x-1/2"
            style={{ left: `${f.x}%`, top: `calc(${f.y}% - 6px)` }}
          >
            <div
              className="plot-fielder flex flex-col items-center whitespace-nowrap leading-tight"
              style={{ animationDelay: `${0.25 + i * 0.07}s` }}
            >
              <span className="h-3 w-3 rounded-full border-2 border-tm-ink bg-white" />
              <span className="mt-1.5 text-xs font-semibold sm:text-sm">{f.label}</span>
              <span className="hidden text-xs text-tm-muted sm:block">{f.note}</span>
            </div>
          </div>
        ))}

        <div
          aria-hidden="true"
          className="absolute -translate-x-1/2 -translate-y-1/2"
          style={{ left: '90%', top: '89%' }}
        >
          <div className="plot-twelfth flex flex-col items-center">
            <span className="flex h-11 w-11 items-center justify-center rounded-full bg-tm-accent text-white sm:h-14 sm:w-14">
              <Mark className="h-6 w-6 sm:h-7 sm:w-7" />
            </span>
            <span className="mt-1 text-xs font-bold text-tm-accent sm:text-sm">Twelfthman</span>
          </div>
        </div>
      </div>
      <figcaption className="mt-6 text-center text-sm text-tm-muted">
        Every booking has to clear seven checks in code, then waits for your Confirm.
      </figcaption>
    </figure>
  )
}
