import { useEffect, useRef, useState, type ReactNode } from 'react'

export const AGE_ATTESTED_KEY = 'twelfthman.age_attested'

function readAttested(): boolean {
  try {
    return localStorage.getItem(AGE_ATTESTED_KEY) !== null
  } catch {
    return false
  }
}

interface Props {
  minAge?: number
  helplineLabel?: string
  helplineUrl?: string
  children: ReactNode
}

export function AgeGate({
  minAge = 18,
  helplineLabel = 'Responsible gaming help',
  helplineUrl = 'https://www.ncpgambling.org/help-treatment/',
  children,
}: Props) {
  const [attested, setAttested] = useState(readAttested)
  const [declined, setDeclined] = useState(false)
  const primary = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!attested) primary.current?.focus()
  }, [attested, declined])

  if (attested) return <>{children}</>

  const attest = () => {
    try {
      localStorage.setItem(AGE_ATTESTED_KEY, new Date().toISOString())
    } catch {
      // storage unavailable: still let this session through
    }
    setAttested(true)
  }

  const btn = 'min-h-11 rounded-full px-6 text-sm font-bold'

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-tm-ink/60 p-5">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="age-gate-title"
        aria-describedby="age-gate-desc"
        className="w-full max-w-md rounded-3xl bg-white p-6 sm:p-8"
      >
        {declined ? (
          <>
            <h2 id="age-gate-title" className="text-2xl font-extrabold tracking-tight">
              Sorry, you can’t continue
            </h2>
            <p id="age-gate-desc" className="mt-3 text-tm-muted">
              Twelfthman is only for people aged {minAge} or older. If gaming is a worry for you or
              someone you know, help is available.
            </p>
            <a
              ref={primary as unknown as React.RefObject<HTMLAnchorElement>}
              href={helplineUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-5 inline-flex min-h-11 items-center font-bold text-tm-accent underline underline-offset-4"
            >
              {helplineLabel}
            </a>
          </>
        ) : (
          <>
            <h2 id="age-gate-title" className="text-2xl font-extrabold tracking-tight">
              Confirm your age
            </h2>
            <p id="age-gate-desc" className="mt-3 text-tm-muted">
              You must be {minAge} or older (19 or 21 in some regions) to use Twelfthman. This is a
              self-declaration only: the backend still enforces age and region rules at booking
              time.
            </p>
            <div className="mt-6 flex flex-col gap-3 sm:flex-row">
              <button
                ref={primary}
                type="button"
                onClick={attest}
                className={`${btn} bg-tm-accent text-white hover:bg-tm-accent-deep`}
              >
                I am {minAge} or older
              </button>
              <button
                type="button"
                onClick={() => setDeclined(true)}
                className={`${btn} border border-tm-line text-tm-ink hover:bg-tm-mist`}
              >
                I’m not old enough
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
