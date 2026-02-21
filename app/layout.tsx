import type { Metadata } from 'next'
import { Inter } from 'next/font/google'
import './globals.css'
import { AuthProvider, LoginButton } from './components/Auth'
import { AdminLink } from './components/AdminLink'
import { NavLinks } from './components/NavLinks'
import { PrefsProvider } from './lib/prefs'
import { SetupPopup } from './components/Preferences'

const inter = Inter({ subsets: ['latin'] })

export const metadata: Metadata = {
  title: 'Scanr — NSE Stock Scanner',
  description: 'Pattern detection, momentum analysis & market insights for NSE stocks. Not investment advice.',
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
        <PrefsProvider>
          <AuthProvider>
            <nav className="h-[48px] border-b border-[var(--border)] bg-[var(--surface)]/80 backdrop-blur-xl sticky top-0 z-50 flex items-center px-4 sm:px-6">
              <a href="/" className="text-sm font-bold tracking-tight mr-6">scanr</a>
              <NavLinks />
              <div className="flex-1" />
              <div className="flex items-center gap-2">
                <AdminLink />
                <LoginButton />
              </div>
            </nav>
            <SetupPopup />
            <div className="text-[9px] text-[var(--text-muted)] opacity-30 text-center py-1 border-t border-[var(--border)] fixed bottom-0 left-0 right-0 bg-[var(--bg)]/90 backdrop-blur z-40">
              For informational purposes only. Not SEBI-registered. Not investment advice. Consult a qualified advisor before trading.
            </div>
            <script dangerouslySetInnerHTML={{ __html: `
              fetch('https://trading-scanner-api.onrender.com/').catch(()=>{});
            `}} />
            {children}
          </AuthProvider>
        </PrefsProvider>
      </body>
    </html>
  )
}
