/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        // Industry-standard trading palette (TradingView/Zerodha inspired)
        bull: '#26a69a',     // teal-green (TradingView standard)
        bear: '#ef5350',     // soft red (TradingView standard)
        accent: '#60a5fa',   // blue-400: links, interactive
        surface: 'var(--surface)',
        'surface-light': 'var(--surface-light)',
      }
    },
  },
  plugins: [],
}
