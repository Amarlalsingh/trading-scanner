import type { Metadata } from 'next'
import { Inter } from 'next/font/google'
import './globals.css'

const inter = Inter({ subsets: ['latin'] })

export const metadata: Metadata = {
  title: 'Trading Scanner',
  description: 'NSE Stock Scanner — Signals, Scores & Charts',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className={`${inter.className} overflow-hidden`}>
        <nav className="h-[52px] border-b border-gray-800 bg-gray-900/90 backdrop-blur sticky top-0 z-50 flex items-center px-4 justify-between">
          <a href="/" className="text-base font-bold tracking-tight">📈 Trading Scanner</a>
          <div className="flex gap-5 text-sm text-gray-400">
            <a href="/" className="hover:text-white transition">Scanner</a>
            <a href="/market" className="hover:text-white transition">Market</a>
            <a href="/results" className="hover:text-white transition">Results</a>
            <a href="/admin" className="hover:text-white transition">Admin</a>
          </div>
        </nav>
        {children}
      </body>
    </html>
  )
}
