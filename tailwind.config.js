/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        bull: '#22c55e',
        bear: '#ef4444',
        surface: 'var(--surface)',
        'surface-light': 'var(--surface-light)',
      }
    },
  },
  plugins: [],
}
