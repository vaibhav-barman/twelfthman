import { describe, expect, it } from 'vitest'
import * as rtl from '@testing-library/react'
import type { MetricsResponse } from '../types'

describe('test harness', () => {
  it('runs and can import testing-library', () => {
    const m: Partial<MetricsResponse> = { requests: 0 }
    expect(1 + 1).toBe(2)
    expect(typeof rtl.render).toBe('function')
    expect(m.requests).toBe(0)
  })
})
