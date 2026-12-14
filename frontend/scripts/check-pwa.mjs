// Run after `npm run build`: asserts the PWA artefacts exist in dist.
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const dist = join(dirname(fileURLToPath(import.meta.url)), '..', 'dist')
const fail = (m) => {
  console.error(`check:pwa FAILED: ${m}`)
  process.exit(1)
}
for (const f of ['manifest.webmanifest', 'sw.js', 'pwa-192.png', 'pwa-512.png', 'pwa-maskable-512.png', 'apple-touch-icon.png'])
  if (!existsSync(join(dist, f))) fail(`dist/${f} missing`)
const manifest = JSON.parse(readFileSync(join(dist, 'manifest.webmanifest'), 'utf8'))
if (manifest.display !== 'standalone' || manifest.start_url !== '/') fail('manifest display/start_url wrong')
if (!manifest.icons?.some((i) => i.purpose === 'maskable')) fail('no maskable icon')
const sw = readFileSync(join(dist, 'sw.js'), 'utf8')
if (/\/api/.test(sw.replace(/navigateFallbackDenylist[\s\S]*/, '')) && /registerRoute\([^)]*api/.test(sw)) fail('sw caches /api')
console.log('check:pwa OK')
