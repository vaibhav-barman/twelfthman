import { describe, expect, it } from 'vitest'
import { createSseParser } from './sse'

type Ev = { event: string; data: string }

const RECORDED =
  'event: step\ndata: {"step":"ROUTING","label":"Routing"}\n\n' +
  ': keep-alive\n\n' +
  'event: step\ndata: {"step":"GENERATING","label":"Writing"}\n\n' +
  'event: final\ndata: {"answer":"hi"}\n\n'

function parseAll(chunks: string[]): Ev[] {
  const out: Ev[] = []
  const p = createSseParser((e) => out.push(e))
  chunks.forEach((c) => p.push(c))
  p.flush()
  return out
}

const EXPECTED: Ev[] = [
  { event: 'step', data: '{"step":"ROUTING","label":"Routing"}' },
  { event: 'step', data: '{"step":"GENERATING","label":"Writing"}' },
  { event: 'final', data: '{"answer":"hi"}' },
]

describe('createSseParser', () => {
  it('parses step, step, final in one chunk (ignoring comments)', () => {
    expect(parseAll([RECORDED])).toEqual(EXPECTED)
  })

  it('handles a split at every index', () => {
    for (let i = 0; i <= RECORDED.length; i++) {
      expect(parseAll([RECORDED.slice(0, i), RECORDED.slice(i)])).toEqual(EXPECTED)
    }
  })

  it('handles one character at a time', () => {
    expect(parseAll(RECORDED.split(''))).toEqual(EXPECTED)
  })

  it('handles CRLF line endings, including split between CR and LF', () => {
    const crlf = RECORDED.replace(/\n/g, '\r\n')
    expect(parseAll([crlf])).toEqual(EXPECTED)
    for (let i = 0; i <= crlf.length; i++) {
      expect(parseAll([crlf.slice(0, i), crlf.slice(i)])).toEqual(EXPECTED)
    }
  })

  it('joins multi-line data with newline', () => {
    expect(parseAll(['event: x\ndata: a\ndata: b\n\n'])).toEqual([
      { event: 'x', data: 'a\nb' },
    ])
  })

  it('defaults event name to message and strips one leading space only', () => {
    expect(parseAll(['data:  x\n\n'])).toEqual([{ event: 'message', data: ' x' }])
  })

  it('parses an error event', () => {
    expect(parseAll(['event: error\ndata: {"message":"boom"}\n\n'])).toEqual([
      { event: 'error', data: '{"message":"boom"}' },
    ])
  })

  it('flush dispatches a trailing unterminated frame', () => {
    expect(parseAll(['event: final\ndata: {}'])).toEqual([
      { event: 'final', data: '{}' },
    ])
  })

  it('does not dispatch comment-only frames', () => {
    expect(parseAll([': ping\n\n'])).toEqual([])
  })
})
