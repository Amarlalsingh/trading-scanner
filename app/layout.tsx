import type { Metadata } from 'next'
import { Inter } from 'next/font/google'
import './globals.css'
import ThemeToggle from './components/ThemeToggle'
import { AuthProvider, LoginButton } from './components/Auth'
import { AdminLink } from './components/AdminLink'
import { NavLinks } from './components/NavLinks'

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
          <nav className="h-[48px] border-b border-[var(--border)] bg-[var(--surface)]/80 backdrop-blur-xl sticky top-0 z-50 flex items-center px-4 sm:px-6">
            {/* Left: logo + nav */}
            <a href="/" className="text-sm font-bold tracking-tight mr-6">scanner</a>
            <NavLinks />
            {/* Right: utilities */}
            <div className="flex-1" />
            <div className="flex items-center gap-2">
              <AdminLink />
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
