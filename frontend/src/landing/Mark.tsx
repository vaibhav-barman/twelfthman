/** The wordmark glyph: a boundary rope with the twelfth player waiting just outside it. */
export function Mark({ className = 'h-6 w-6' }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true" fill="none">
      <circle cx="10.5" cy="10.5" r="8.5" stroke="currentColor" strokeWidth="1.75" />
      <rect x="9" y="6.75" width="3" height="7.5" rx="1" fill="currentColor" />
      <circle cx="19.75" cy="19.75" r="3.25" fill="currentColor" />
    </svg>
  )
}
