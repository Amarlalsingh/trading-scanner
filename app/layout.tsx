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
  title: 'ScanToTrade — Automated NSE Stock Scanner | Breakouts, Patterns & Alerts',
  description: 'AI-powered scanner detects chart patterns, 52W breakouts, and EMA surfer setups across 3,000+ NSE stocks daily. Free Telegram alerts with entry, SL & target.',
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#f9fafb' },
    { media: '(prefers-color-scheme: dark)', color: '#0e1117' },
  ],
  viewport: { width: 'device-width', initialScale: 1, maximumScale: 1, userScalable: false },
  appleWebApp: { capable: true, statusBarStyle: 'black-translucent', title: 'ScanToTrade' },
  openGraph: {
    title: 'ScanToTrade — Automated NSE Stock Scanner',
    description: 'Detects breakouts, cup & handles, trendline breaks across 3,000+ NSE stocks. Free daily Telegram alerts.',
    type: 'website',
  },
  twitter: {
    card: 'summary_large_image',
    title: 'ScanToTrade — Automated NSE Stock Scanner',
    description: 'AI scans 3,000+ NSE stocks daily for breakouts & patterns. Free Telegram alerts.',
  },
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
      <body className={`${inter.className}`}>
        <PrefsProvider>
          <AuthProvider>
            <nav className="h-[48px] border-b border-[var(--border)] bg-[var(--surface)]/80 backdrop-blur-xl sticky top-0 z-50 flex items-center px-4 sm:px-6">
              <a href="/" className="text-sm font-bold tracking-tight mr-3 sm:mr-6">ScanToTrade</a>
              <NavLinks />
              <div className="flex-1" />
              <div className="flex items-center gap-2">
                <AdminLink />
                <LoginButton />
              </div>
            </nav>
            <SetupPopup />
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
