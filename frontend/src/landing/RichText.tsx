import { Fragment, type ReactNode } from 'react'

/** Minimal formatting for model replies: bullets, **bold** and inline [Source: …] citations. */
function inline(text: string): ReactNode[] {
  return text.split(/(\[Source:[^\]]+\]|\*\*[^*]+\*\*)/g).map((part, i) => {
    if (part.startsWith('[Source:')) {
      return (
        <span
          key={i}
          className="mx-0.5 rounded bg-tm-accent-soft px-1.5 py-0.5 text-[0.8em] font-medium text-tm-accent-deep [box-decoration-break:clone]"
        >
          {part.slice(8, -1).trim()}
        </span>
      )
    }
    if (part.startsWith('**') && part.endsWith('**')) {
      return <strong key={i}>{part.slice(2, -2)}</strong>
    }
    return <Fragment key={i}>{part}</Fragment>
  })
}

export function RichText({ text }: { text: string }) {
  return (
    <div className="space-y-1.5 break-words">
      {text
        .split('\n')
        .filter((line) => line.trim())
        .map((line, i) => {
          const bullet = /^\s*(?:[-*•]|\d+\.)\s+/.exec(line)
          if (bullet) {
            const marker = /\d/.test(bullet[0]) ? bullet[0].trim() : '•'
            return (
              <p key={i} className="flex gap-2">
                <span className="shrink-0 text-tm-muted">{marker}</span>
                <span>{inline(line.slice(bullet[0].length))}</span>
              </p>
            )
          }
          return <p key={i}>{inline(line.replace(/^#+\s*/, ''))}</p>
        })}
    </div>
  )
}
