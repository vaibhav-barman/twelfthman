import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { StepIndicator } from './StepIndicator'
import type { StreamStepEvent } from '../types'

const s = (step: StreamStepEvent['step'], label: string): StreamStepEvent => ({ step, label })

afterEach(cleanup)

describe('StepIndicator', () => {
  it('renders nothing when idle with no steps', () => {
    const { container } = render(<StepIndicator steps={[]} currentStep={null} loading={false} />)
    expect(container.firstChild).toBeNull()
  })

  it('shows the current label and the completed steps', () => {
    const routing = s('ROUTING', 'Understanding your question')
    const retrieving = s('RETRIEVING', 'Searching the rules')
    render(<StepIndicator steps={[routing, retrieving]} currentStep={retrieving} loading />)
    const region = screen.getByRole('status')
    expect(region.getAttribute('aria-live')).toBe('polite')
    expect(screen.getAllByText('Searching the rules').length).toBeGreaterThan(0)
    const done = screen.getByRole('list', { name: 'Completed steps' })
    expect(done.textContent).toContain('Understanding your question')
    expect(done.textContent).not.toContain('Searching the rules')
  })

  it('shows a generic label while loading before the first step', () => {
    render(<StepIndicator steps={[]} currentStep={null} loading />)
    expect(screen.getByRole('status').textContent).toContain('Working on it')
  })

  it('uses motion-safe for the animation', () => {
    render(<StepIndicator steps={[]} currentStep={null} loading />)
    expect(document.querySelector('.motion-safe\\:animate-pulse')).not.toBeNull()
    expect(document.querySelector('.animate-pulse:not([class*="motion-safe"])')).toBeNull()
  })
})
