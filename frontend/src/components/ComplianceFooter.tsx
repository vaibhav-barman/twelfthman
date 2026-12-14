import { useEffect, useState } from 'react'
import { fetchComplianceConfig } from '../api'
import type { ComplianceConfigResponse } from '../types'

export const DEFAULT_DISCLAIMER = 'Advice only — not affiliated with any fantasy sports operator.'

/** Fetches the compliance config once; stays null if the request fails. */
export function useComplianceConfig(): ComplianceConfigResponse | null {
  const [config, setConfig] = useState<ComplianceConfigResponse | null>(null)
  useEffect(() => {
    let live = true
    fetchComplianceConfig()
      .then((c) => live && setConfig(c))
      .catch(() => undefined)
    return () => {
      live = false
    }
  }, [])
  return config
}

export function ageNotice(config: ComplianceConfigResponse | null): string {
  if (!config) return '18+ only.'
  const base = config.default_min_age
  const higher = [...new Set(config.regions.map((r) => r.min_age))]
    .filter((a) => a > base)
    .sort((a, b) => a - b)
  if (higher.length === 0) return `${base}+ only.`
  return `${base}+ only; ${higher.map((a) => `${a}+`).join(' or ')} in some regions.`
}

const linkClass = 'inline-flex min-h-11 items-center underline underline-offset-4 hover:text-tm-ink'

export function ComplianceFooter({ config }: { config: ComplianceConfigResponse | null }) {
  const rg = config?.responsible_gaming
  return (
    <section aria-label="Compliance" className="text-sm text-tm-muted">
      <p className="max-w-[70ch]">{config?.disclaimer || DEFAULT_DISCLAIMER}</p>
      <p className="mt-2 max-w-[70ch]">
        {ageNotice(config)} Play responsibly: paid contests carry a risk of losing money.
      </p>
      {rg && (
        <ul className="mt-2 flex flex-wrap items-center gap-x-6">
          <li>
            <a href={rg.helpline_url} target="_blank" rel="noopener noreferrer" className={linkClass}>
              {rg.helpline_label}
            </a>
          </li>
          {rg.links.map((l) => (
            <li key={l.url}>
              <a href={l.url} target="_blank" rel="noopener noreferrer" className={linkClass}>
                {l.label}
              </a>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
