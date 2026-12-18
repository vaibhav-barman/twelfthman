import { Mark } from './Mark'

// The eight blocking checks in FantasyEngine.check_booking_eligibility, with the same labels
// the booking card shows (test_landing_checks.py keeps them in step). Positions are
// percentages of a square plot: eight fielders evenly set around the pitch, turned 22.5°
// so the twelfth man's run in from the bottom right passes between two of them.
const FIELDERS = [
  { x: 33, y: 16, label: 'Entries open', note: 'before match lock' },
  { x: 59, y: 16, label: 'Identity verified', note: 'KYC for paid play' },
  { x: 73.7, y: 34.1, label: 'Location eligible', note: 'your state allows it' },
  { x: 73.7, y: 57.9, label: 'Age eligible', note: '18+, 21+ in MA' },
  { x: 57.5, y: 74.6, label: 'Spots available', note: 'contest not full' },
  { x: 34.5, y: 74.6, label: 'Entry limit', note: 'under your max' },
  { x: 18.3, y: 57.9, label: 'Wallet balance', note: 'covers the fee' },
  { x: 18.3, y: 34.1, label: 'Saved XI valid', note: 'credits, roles, teams' },
]

export function FieldPlot() {
  return (
    <figure className="mx-auto w-full max-w-[520px]">
      <div
        role="img"
        aria-label="A cricket field where eight fielders are the eight checks run on every booking: entries open, identity verified, location eligible, age eligible, spots available, entry limit, wallet balance and saved XI valid. Twelfthman waits outside the boundary."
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
            rx="15"
            ry="17.5"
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
            d="M87 87.5C82 80 66 68 53.5 57"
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
              className="plot-fielder flex flex-col items-center text-center leading-tight"
              style={{ animationDelay: `${0.25 + i * 0.07}s` }}
            >
              <span className="h-3 w-3 rounded-full border-2 border-tm-ink bg-white" />
              <span className="mt-1.5 w-[4.5rem] text-[11px] font-semibold sm:w-auto sm:whitespace-nowrap sm:text-sm">
                {f.label}
              </span>
              <span className="hidden whitespace-nowrap text-xs text-tm-muted sm:block">{f.note}</span>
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
        Every booking has to clear eight checks in code, then waits for your Confirm.
      </figcaption>
    </figure>
  )
}
