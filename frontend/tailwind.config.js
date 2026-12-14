/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        // Shared palette for "/" and "/dashboard": white ground, navy ink, one cobalt accent.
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
      spacing: {
        'safe-top': 'env(safe-area-inset-top)',
        'safe-bottom': 'env(safe-area-inset-bottom)',
      },
      fontFamily: {
        landing: ['Schibsted Grotesk', 'ui-sans-serif', 'system-ui', 'sans-serif'],
      },
    },
  },
  plugins: [],
}
