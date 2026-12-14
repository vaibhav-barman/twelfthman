import { describe, expect, it } from 'vitest'
import { pwaOptions } from '../pwa.config'
import tailwindSrc from '../tailwind.config.js?raw'

describe('pwa config', () => {
  const deny = pwaOptions.workbox!.navigateFallbackDenylist!
  it.each(['/api/v1/chat', '/health', '/docs', '/openapi.json'])('denies %s from the nav fallback', (p) => {
    expect(deny.some((r) => r.test(p))).toBe(true)
  })
  it('does not deny normal routes', () => {
    expect(deny.some((r) => r.test('/dashboard'))).toBe(false)
  })
  it('has no runtime caching', () => {
    expect(pwaOptions.workbox).not.toHaveProperty('runtimeCaching')
  })
  it('has the specified manifest', () => {
    const m = pwaOptions.manifest as Record<string, any>
    expect(m).toMatchObject({ name: 'TwelfthMan', short_name: 'TwelfthMan', start_url: '/', scope: '/', display: 'standalone' })
    expect(m.theme_color.toLowerCase()).toBe(/accent: '(#[0-9A-Fa-f]{6})'/.exec(tailwindSrc)![1].toLowerCase())
    expect(m.background_color).toBeTruthy()
    expect(m.icons.map((i: any) => `${i.sizes}:${i.purpose}`)).toEqual(['192x192:any', '512x512:any', '512x512:maskable'])
    expect(pwaOptions.registerType).toBe('autoUpdate')
  })
})
