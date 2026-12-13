/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        pitch: {
          950: '#0B1120',
          900: '#10182A',
          850: '#141E33',
          800: '#1A2640',
        },
        emeraldBrand: '#10B981',
        goldBrand: '#F59E0B',
        // Landing page palette ("/"): white ground, navy ink, one cobalt accent.
        tm: {
          ink: '#0E1530',
          muted: '#4B5372',
          line: '#DDE1EE',
          mist: '#F4F6FC',
          accent: '#2440E6',
          'accent-deep': '#1A30B8',
          'accent-soft': '#EAEDFD',
          ok: '#0B6E46',
          warn: '#7A4B00',
          'warn-soft': '#FFF2D6',
          bad: '#A8221A',
          'bad-soft': '#FDECEA',
        },
      },
      fontFamily: {
        landing: ['Schibsted Grotesk', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        sans: ['Inter', 'ui-sans-serif', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
    },
  },
  plugins: [],
}
