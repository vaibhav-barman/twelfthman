import type { VitePWAOptions } from 'vite-plugin-pwa'

// Colours mirror the `tm` palette in tailwind.config.js (accent for the browser chrome, white ground).
export const THEME_COLOR = '#2440E6'
export const BACKGROUND_COLOR = '#FFFFFF'

export const pwaOptions: Partial<VitePWAOptions> = {
  registerType: 'autoUpdate',
  injectRegister: 'auto',
  includeAssets: ['apple-touch-icon.png'],
  manifest: {
    name: 'TwelfthMan',
    short_name: 'TwelfthMan',
    description: 'Fantasy-cricket match-day co-pilot',
    start_url: '/',
    scope: '/',
    display: 'standalone',
    theme_color: THEME_COLOR,
    background_color: BACKGROUND_COLOR,
    icons: [
      { src: '/pwa-192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
      { src: '/pwa-512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
      { src: '/pwa-maskable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
    ],
  },
  // App shell only: no runtimeCaching, so API calls and SSE streams always hit the network.
  workbox: {
    globPatterns: ['**/*.{js,css,html,svg,png,ico,woff2}'],
    navigateFallback: '/index.html',
    navigateFallbackDenylist: [/^\/api/, /^\/health/, /^\/docs/, /^\/openapi\.json/],
  },
}
