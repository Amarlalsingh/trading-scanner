/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      colors: {
        bull: '#22c55e',
        bear: '#ef4444',
        surface: '#111827',
        'surface-light': '#1f2937',
      }
    },
  },
  plugins: [],
}
