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
        label: ['10px', { lineHeight: '14px', letterSpacing: '0.04em' }],
        body: ['12px', { lineHeight: '18px' }],
        title: ['14px', { lineHeight: '20px' }],
        hero: ['18px', { lineHeight: '24px' }],
      },
    },
  },
  plugins: [],
}
