import type { Metadata } from 'next'
import { Inter } from 'next/font/google'
import './globals.css'
import { AuthProvider, LoginButton } from './components/Auth'
import { AdminLink } from './components/AdminLink'
import { NavLinks } from './components/NavLinks'
import { PrefsProvider } from './lib/prefs'
import { SetupPopup } from './components/Preferences'
import { NextAuthProvider } from './components/NextAuthProvider'

const inter = Inter({ subsets: ['latin'] })

export const metadata: Metadata = {
  title: 'ScanBreakout — Stock Breakout Scanner | Breakouts, Patterns & Alerts',
  description: 'Automated scanner detects chart patterns, 52W breakouts, and EMA surfer setups across 3,000+ NSE stocks daily. Free Telegram alerts with entry, SL & target.',
  metadataBase: new URL('https://scanbreakout.com'),
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#f9fafb' },
    { media: '(prefers-color-scheme: dark)', color: '#0e1117' },
  ],
  viewport: { width: 'device-width', initialScale: 1, maximumScale: 1, userScalable: false },
  appleWebApp: { capable: true, statusBarStyle: 'black-translucent', title: 'ScanBreakout' },
  openGraph: {
    title: 'ScanBreakout — Stock Breakout Scanner',
    description: 'Scans 3,000+ NSE stocks daily for breakouts, chart patterns & EMA setups. Free Telegram alerts with entry, SL & target.',
    type: 'website',
    url: 'https://scanbreakout.com',
    siteName: 'ScanBreakout',
  },
  twitter: {
    card: 'summary_large_image',
    title: 'ScanBreakout — Stock Breakout Scanner',
    description: 'Scans 3,000+ stocks daily for breakouts & patterns. Free Telegram alerts.',
  },
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        {/* Google Analytics */}
        <script async src="https://www.googletagmanager.com/gtag/js?id=G-R70WBWT2EL" />
        <script dangerouslySetInnerHTML={{ __html: `
          window.dataLayer = window.dataLayer || [];
          function gtag(){dataLayer.push(arguments);}
          gtag('js', new Date());
          gtag('config', 'G-R70WBWT2EL');
        `}} />
        <script dangerouslySetInnerHTML={{ __html: `
          try { if (localStorage.theme === 'dark') document.documentElement.classList.add('dark');
          } catch {}
        `}} />
      </head>
      <body className={`${inter.className}`}>
        <NextAuthProvider>
        <PrefsProvider>
          <AuthProvider>
            <nav className="h-[48px] border-b border-[var(--border)] bg-[var(--surface)]/80 backdrop-blur-xl sticky top-0 z-50 flex items-center px-4 sm:px-6">
              <a href="/" className="flex items-center gap-2 mr-3 sm:mr-6">
                <svg width="22" height="22" viewBox="0 0 120 120" fill="none" className="flex-shrink-0">
                  <rect width="120" height="120" rx="26" fill="#0f172a"/>
                  <line x1="20" y1="75" x2="100" y2="75" stroke="#334155" strokeWidth="2.5"/>
                  <rect x="48" y="42" width="24" height="33" rx="3" fill="#22c55e"/>
                  <line x1="60" y1="42" x2="60" y2="20" stroke="#22c55e" strokeWidth="3" strokeLinecap="round"/>
                  <polyline points="52,28 60,20 68,28" stroke="#22c55e" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" fill="none"/>
                  <line x1="60" y1="75" x2="60" y2="88" stroke="#22c55e" strokeWidth="3" strokeLinecap="round"/>
                  <line x1="20" y1="55" x2="38" y2="55" stroke="#334155" strokeWidth="2" strokeLinecap="round"/>
                  <line x1="20" y1="65" x2="38" y2="65" stroke="#334155" strokeWidth="2" strokeLinecap="round"/>
                  <line x1="82" y1="55" x2="100" y2="55" stroke="#334155" strokeWidth="2" strokeLinecap="round"/>
                  <line x1="82" y1="65" x2="100" y2="65" stroke="#334155" strokeWidth="2" strokeLinecap="round"/>
                </svg>
                <span className="text-sm font-bold tracking-tight">ScanBreakout</span>
              </a>
              <NavLinks />
              <div className="flex-1" />
              <div className="flex items-center gap-2 shrink-0 whitespace-nowrap">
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
        </NextAuthProvider>
      </body>
    </html>
  )
}
