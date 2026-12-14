// Renders the Mark glyph (white on the tm accent) to PNG icons using only node built-ins.
// Usage: node scripts/gen-icons.mjs
import { deflateSync } from 'node:zlib'
import { writeFileSync, mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const out = join(dirname(fileURLToPath(import.meta.url)), '..', 'public')
mkdirSync(out, { recursive: true })
const BG = [0x24, 0x40, 0xe6] // tm.accent
const FG = [255, 255, 255]

// Mark geometry in a 24x24 viewBox (see src/landing/Mark.tsx).
function inMark(x, y) {
  const d = Math.hypot(x - 10.5, y - 10.5)
  if (Math.abs(d - 8.5) <= 0.875) return true // ring, stroke 1.75
  if (x >= 9 && x <= 12 && y >= 6.75 && y <= 14.25) return true
  return Math.hypot(x - 19.75, y - 19.75) <= 3.25
}

const crcTable = Array.from({ length: 256 }, (_, n) => {
  let c = n
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
  return c >>> 0
})
const crc = (buf) => {
  let c = 0xffffffff
  for (const b of buf) c = crcTable[(c ^ b) & 255] ^ (c >>> 8)
  return (c ^ 0xffffffff) >>> 0
}
const chunk = (type, data) => {
  const t = Buffer.from(type)
  const len = Buffer.alloc(4)
  len.writeUInt32BE(data.length)
  const c = Buffer.alloc(4)
  c.writeUInt32BE(crc(Buffer.concat([t, data])))
  return Buffer.concat([len, t, data, c])
}

function png(size, markFraction) {
  const SS = 3
  const span = 24 / markFraction // viewBox units covering the whole icon
  const off = (span - 24) / 2
  const raw = Buffer.alloc((size * 3 + 1) * size)
  for (let py = 0; py < size; py++) {
    raw[py * (size * 3 + 1)] = 0
    for (let px = 0; px < size; px++) {
      let hits = 0
      for (let sy = 0; sy < SS; sy++)
        for (let sx = 0; sx < SS; sx++) {
          const x = ((px + (sx + 0.5) / SS) / size) * span - off
          const y = ((py + (sy + 0.5) / SS) / size) * span - off
          if (inMark(x, y)) hits++
        }
      const a = hits / (SS * SS)
      for (let i = 0; i < 3; i++)
        raw[py * (size * 3 + 1) + 1 + px * 3 + i] = Math.round(BG[i] * (1 - a) + FG[i] * a)
    }
  }
  const ihdr = Buffer.alloc(13)
  ihdr.writeUInt32BE(size, 0)
  ihdr.writeUInt32BE(size, 4)
  ihdr[8] = 8
  ihdr[9] = 2
  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk('IHDR', ihdr),
    chunk('IDAT', deflateSync(raw)),
    chunk('IEND', Buffer.alloc(0)),
  ])
}

const files = [
  ['pwa-192.png', 192, 0.7],
  ['pwa-512.png', 512, 0.7],
  ['pwa-maskable-512.png', 512, 0.55], // keeps the mark inside the 80% safe zone
  ['apple-touch-icon.png', 180, 0.7],
]
for (const [name, size, frac] of files) writeFileSync(join(out, name), png(size, frac))
console.log('wrote', files.map((f) => f[0]).join(', '))
