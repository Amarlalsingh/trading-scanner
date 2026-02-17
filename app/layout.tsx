import type { Metadata } from 'next'
import { Inter } from 'next/font/google'
import './globals.css'
import ThemeToggle from './components/ThemeToggle'
import { AuthProvider, LoginButton } from './components/Auth'

const inter = Inter({ subsets: ['latin'] })

export const metadata: Metadata = {
  title: 'Trading Scanner',
  description: 'NSE Stock Scanner — Signals, Scores & Charts',
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: `
          try { if (localStorage.theme === 'dark') document.documentElement.classList.add('dark');
          } catch {}
        `}} />
      </head>
      <body className={`${inter.className} overflow-hidden`}>
        <AuthProvider>
          <nav className="h-[52px] border-b border-[var(--border)] bg-[var(--surface)]/90 backdrop-blur sticky top-0 z-50 flex items-center px-4 justify-between">
            <a href="/" className="text-base font-bold tracking-tight">📈 Scanner</a>
            <div className="flex gap-3 sm:gap-5 text-sm text-[var(--text-muted)] items-center overflow-x-auto">
              <a href="/" className="hover:text-[var(--text)] transition whitespace-nowrap">Scanner</a>
              <a href="/market" className="hover:text-[var(--text)] transition whitespace-nowrap">Market</a>
              <a href="/results" className="hover:text-[var(--text)] transition whitespace-nowrap">Results</a>
              <a href="/admin" className="hover:text-[var(--text)] transition hidden sm:block">Admin</a>
              <ThemeToggle />
              <LoginButton />
            </div>
          </nav>
          <script dangerouslySetInnerHTML={{ __html: `
            fetch('https://trading-scanner-api.onrender.com/').catch(()=>{});
          `}} />
          {children}
        </AuthProvider>
      </body>
    </html>
  )
}
