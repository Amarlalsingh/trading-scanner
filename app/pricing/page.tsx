'use client'
import Link from 'next/link'
import { PAYWALL_ENABLED, PRO_PRICE_INR } from '../lib/paywall'

const FREE_FEATURES = [
  'Full scanner — all 3,000+ NSE stocks',
  'All pattern types (52W, Trendline, EMA, Harmonic)',
  'Market breadth & sector rotation dashboard',
  'Earnings intelligence — result history & concall tone',
  'Track record — full signal history',
  'Telegram: Signal of the Day',
  'Watchlist up to 10 stocks',
]

const PRO_FEATURES = [
  'Everything in Free',
  'Unlimited watchlist',
  'Telegram: all daily breakout alerts with chart images',
  'Full relative strength — all stocks ranked',
  'Weekly performance digest on Telegram',
  'Priority support',
]

export default function PricingPage() {
  return (
    <div className="max-w-3xl mx-auto px-4 py-10">
      <div className="text-center mb-10">
        <h1 className="text-2xl font-bold mb-2">Simple pricing</h1>
        <p className="text-[var(--text-muted)] text-sm">Start free. Upgrade when you need more.</p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {/* Free */}
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6">
          <div className="mb-4">
            <div className="text-body font-semibold text-[var(--text-muted)] uppercase tracking-widest mb-1">Free</div>
            <div className="text-3xl font-bold">₹0</div>
            <div className="text-label text-[var(--text-muted)]">forever</div>
          </div>
          <Link href="/scan"
            className="block w-full text-center px-4 py-2.5 rounded-xl border border-[var(--border)] font-semibold text-sm hover:border-accent/30 transition mb-6">
            Get started free
          </Link>
          <ul className="space-y-2">
            {FREE_FEATURES.map(f => (
              <li key={f} className="flex items-start gap-2 text-label text-[var(--text-muted)]">
                <span className="text-bull mt-0.5 flex-shrink-0">✓</span>{f}
              </li>
            ))}
          </ul>
        </div>

        {/* Pro */}
        <div className="rounded-2xl border border-accent/30 bg-accent/[0.03] p-6 relative">
          <div className="absolute top-4 right-4 text-label px-2 py-0.5 rounded-full bg-accent/10 text-accent font-bold">
            {PAYWALL_ENABLED ? 'Pro' : 'Coming soon'}
          </div>
          <div className="mb-4">
            <div className="text-body font-semibold text-accent uppercase tracking-widest mb-1">Pro</div>
            <div className="text-3xl font-bold">₹{PRO_PRICE_INR}</div>
            <div className="text-label text-[var(--text-muted)]">per month</div>
          </div>
          {PAYWALL_ENABLED ? (
            <button className="block w-full text-center px-4 py-2.5 rounded-xl bg-accent text-white font-semibold text-sm hover:bg-accent/90 transition mb-6">
              Upgrade to Pro
            </button>
          ) : (
            <a href="https://t.me/ScanToTrade" target="_blank" rel="noopener"
              className="block w-full text-center px-4 py-2.5 rounded-xl bg-accent text-white font-semibold text-sm hover:bg-accent/90 transition mb-6">
              Join waitlist on Telegram
            </a>
          )}
          <ul className="space-y-2">
            {PRO_FEATURES.map(f => (
              <li key={f} className="flex items-start gap-2 text-label text-[var(--text-muted)]">
                <span className="text-accent mt-0.5 flex-shrink-0">✓</span>{f}
              </li>
            ))}
          </ul>
        </div>
      </div>

      <p className="text-center text-label text-[var(--text-muted)] mt-8">
        Not SEBI registered. For educational purposes only.{' '}
        <Link href="/" className="text-accent hover:underline">Back to home</Link>
      </p>
    </div>
  )
}
