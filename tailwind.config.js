/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        bull: '#26a69a',
        bear: '#ef5350',
        accent: '#60a5fa',
        surface: 'var(--surface)',
        'surface-light': 'var(--surface-light)',
      },
      fontSize: {
        label: ['11px', { lineHeight: '16px', letterSpacing: '0.03em' }],
        body: ['13px', { lineHeight: '20px' }],
        title: ['15px', { lineHeight: '22px' }],
        hero: ['20px', { lineHeight: '28px' }],
      },
    },
  },
  plugins: [],
}
