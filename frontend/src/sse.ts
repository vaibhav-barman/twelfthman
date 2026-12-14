export interface SseEvent {
  event: string
  data: string
}

/**
 * Incremental Server-Sent Events parser. Feed decoded text chunks via push();
 * frames are dispatched when a blank line completes them. Chunks may split
 * anywhere, including between CR and LF.
 */
export function createSseParser(onEvent: (e: SseEvent) => void) {
  let buffer = ''
  let eventName = ''
  let dataLines: string[] = []

  function dispatch() {
    if (dataLines.length > 0) {
      onEvent({ event: eventName || 'message', data: dataLines.join('\n') })
    }
    eventName = ''
    dataLines = []
  }

  function handleLine(line: string) {
    if (line === '') return dispatch()
    if (line.startsWith(':')) return
    const idx = line.indexOf(':')
    const field = idx === -1 ? line : line.slice(0, idx)
    let value = idx === -1 ? '' : line.slice(idx + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') eventName = value
    else if (field === 'data') dataLines.push(value)
  }

  function drain(final: boolean) {
    let start = 0
    for (let i = 0; i < buffer.length; i++) {
      const ch = buffer[i]
      if (ch === '\n') {
        handleLine(buffer.slice(start, i))
        start = i + 1
      } else if (ch === '\r') {
        if (i + 1 >= buffer.length && !final) break // maybe CRLF split across chunks
        handleLine(buffer.slice(start, i))
        if (buffer[i + 1] === '\n') i++
        start = i + 1
      }
    }
    buffer = buffer.slice(start)
  }

  return {
    push(chunk: string) {
      buffer += chunk
      drain(false)
    },
    flush() {
      drain(true)
      if (buffer !== '') {
        handleLine(buffer)
        buffer = ''
      }
      dispatch()
    },
  }
}
