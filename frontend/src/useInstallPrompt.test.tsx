import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, renderHook, screen } from '@testing-library/react'
import { useInstallPrompt } from './useInstallPrompt'
import { InstallButton } from './components/InstallButton'

function fakeEvent(outcome: 'accepted' | 'dismissed' = 'accepted') {
  const e = new Event('beforeinstallprompt', { cancelable: true }) as any
  e.prompt = vi.fn().mockResolvedValue(undefined)
  e.userChoice = Promise.resolve({ outcome })
  return e
}

afterEach(cleanup)

describe('useInstallPrompt', () => {
  it('starts hidden, captures the event and prevents default', () => {
    const { result } = renderHook(() => useInstallPrompt())
    expect(result.current.canInstall).toBe(false)
    const e = fakeEvent()
    act(() => {
      window.dispatchEvent(e)
    })
    expect(e.defaultPrevented).toBe(true)
    expect(result.current.canInstall).toBe(true)
  })

  it('install() prompts then hides after the user choice', async () => {
    const { result } = renderHook(() => useInstallPrompt())
    const e = fakeEvent('dismissed')
    act(() => {
      window.dispatchEvent(e)
    })
    await act(async () => {
      await result.current.install()
    })
    expect(e.prompt).toHaveBeenCalledOnce()
    expect(result.current.canInstall).toBe(false)
  })

  it('hides on appinstalled', () => {
    const { result } = renderHook(() => useInstallPrompt())
    act(() => {
      window.dispatchEvent(fakeEvent())
    })
    act(() => {
      window.dispatchEvent(new Event('appinstalled'))
    })
    expect(result.current.canInstall).toBe(false)
  })
})

describe('InstallButton', () => {
  it('renders nothing until installable, then a 44px button', () => {
    const { container } = render(<InstallButton />)
    expect(container.innerHTML).toBe('')
    act(() => {
      window.dispatchEvent(fakeEvent())
    })
    const btn = screen.getByRole('button', { name: /install app/i })
    expect(btn.className).toContain('h-11')
  })
})
