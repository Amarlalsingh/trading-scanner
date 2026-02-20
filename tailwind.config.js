/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        // Softer, desaturated palette — easier on eyes in dark mode
        bull: '#4ade80',     // green-400: softer than green-500
        bear: '#f87171',     // red-400: softer than red-500
        accent: '#60a5fa',   // blue-400: links, interactive
        surface: 'var(--surface)',
        'surface-light': 'var(--surface-light)',
      }
    },
  },
  plugins: [],
}
