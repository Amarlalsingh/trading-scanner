'use client'
import Link from 'next/link'
import { PAYWALL_ENABLED, PRO_PRICE_INR } from '../lib/paywall'

const COMPARE = [
  { feature: 'Full scanner — 3,000+ NSE stocks', free: true, pro: true },
  { feature: 'All chart patterns + harmonic detection', free: true, pro: true },
  { feature: 'Market breadth & sector rotation', free: true, pro: true },
  { feature: 'Earnings intelligence (result history)', free: true, pro: true },
  { feature: 'Track record — full signal history', free: true, pro: true },
  { feature: 'Watchlist', free: '10 stocks', pro: 'Unlimited' },
  { feature: 'Telegram alerts', free: 'Signal of the Day only', pro: 'All daily breakouts + chart images' },
  { feature: 'Relative strength ranking', free: 'Top 20 stocks', pro: 'All stocks' },
  { feature: 'Weekly performance digest', free: false, pro: true },
]

export default function PricingPage() {
  return (
    <div className="max-w-2xl mx-auto px-4 py-10 h-[calc(100vh-48px)] overflow-y-auto scrollbar-hide">
      <div className="text-center mb-8">
        <h1 className="text-2xl font-bold mb-2">Simple, honest pricing</h1>
        <p className="text-[var(--text-muted)] text-sm">One trade pays for months of Pro. Start free, upgrade when ready.</p>
      </div>

      {/* Plan cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-8">
        {/* Free */}
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6">
          <div className="mb-5">
            <div className="text-label font-semibold text-[var(--text-muted)] uppercase tracking-widest mb-2">Free</div>
            <div className="flex items-end gap-1 mb-1">
              <span className="text-3xl font-bold">₹0</span>
              <span className="text-[var(--text-muted)] text-sm mb-1">/ month</span>
            </div>
            <p className="text-label text-[var(--text-muted)]">Everything you need to get started.</p>
          </div>
          <Link href="/scan"
            className="block w-full text-center px-4 py-2.5 rounded-xl border border-[var(--border)] font-semibold text-sm hover:border-accent/30 transition">
            Start scanning free
          </Link>
        </div>

        {/* Pro */}
        <div className="rounded-2xl border-2 border-accent/40 bg-accent/[0.03] p-6 relative">
          {!PAYWALL_ENABLED && (
            <div className="absolute -top-3 left-1/2 -translate-x-1/2 text-label px-3 py-0.5 rounded-full bg-accent text-white font-bold whitespace-nowrap">
              Launching soon
            </div>
          )}
          <div className="mb-5">
            <div className="text-label font-semibold text-accent uppercase tracking-widest mb-2">Pro</div>
            <div className="flex items-end gap-1 mb-1">
              <span className="text-3xl font-bold">₹{PRO_PRICE_INR}</span>
              <span className="text-[var(--text-muted)] text-sm mb-1">/ month</span>
            </div>
            <p className="text-label text-[var(--text-muted)]">For serious swing traders who want every edge.</p>
          </div>
          {PAYWALL_ENABLED ? (
            <button className="block w-full text-center px-4 py-2.5 rounded-xl bg-accent text-white font-semibold text-sm hover:bg-accent/90 transition">
              Try free for 7 days
            </button>
          ) : (
            <a href="https://t.me/ScanToTrade" target="_blank" rel="noopener"
              className="block w-full text-center px-4 py-2.5 rounded-xl bg-accent text-white font-semibold text-sm hover:bg-accent/90 transition">
              Join waitlist → get 1 month free
            </a>
          )}
          <p className="text-center text-label text-[var(--text-muted)] mt-2">No credit card needed to try</p>
        </div>
      </div>

      {/* Comparison table */}
      <div className="rounded-xl border border-[var(--border)] overflow-hidden mb-8">
        <div className="grid grid-cols-3 px-4 py-2 bg-[var(--surface)] border-b border-[var(--border)]">
          <div className="text-label font-semibold text-[var(--text-muted)]">Feature</div>
          <div className="text-label font-semibold text-center text-[var(--text-muted)]">Free</div>
          <div className="text-label font-semibold text-center text-accent">Pro</div>
        </div>
        {COMPARE.map((row, i) => (
          <div key={i} className={`grid grid-cols-3 px-4 py-2.5 text-label border-b border-[var(--border)]/50 last:border-0 ${i % 2 === 0 ? '' : 'bg-[var(--surface)]/40'}`}>
            <div className="text-[var(--text-muted)] pr-2">{row.feature}</div>
            <div className="text-center">
              {row.free === true ? <span className="text-bull">✓</span>
                : row.free === false ? <span className="text-[var(--text-muted)] opacity-30">—</span>
                : <span className="text-[var(--text-muted)]">{row.free}</span>}
            </div>
            <div className="text-center">
              {row.pro === true ? <span className="text-bull">✓</span>
                : row.pro === false ? <span className="text-[var(--text-muted)] opacity-30">—</span>
                : <span className="text-accent font-medium">{row.pro}</span>}
            </div>
          </div>
        ))}
      </div>

      {/* FAQ */}
      <div className="space-y-3 mb-8">
        {[
          { q: 'Why ₹299?', a: 'One good trade from our signals covers 6 months of Pro. We priced it so it pays for itself quickly.' },
          { q: 'Can I cancel anytime?', a: 'Yes. Cancel before your next billing date and you won\'t be charged again.' },
          { q: 'Is there a free trial?', a: 'Yes — 7 days free when Pro launches. No credit card needed.' },
          { q: 'What payment methods?', a: 'UPI, credit/debit cards, net banking via Razorpay.' },
        ].map((f, i) => (
          <div key={i} className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
            <div className="text-sm font-semibold mb-1">{f.q}</div>
            <div className="text-label text-[var(--text-muted)]">{f.a}</div>
          </div>
        ))}
      </div>

      <p className="text-center text-label text-[var(--text-muted)]">
        Not SEBI registered. For educational purposes only.{' '}
        <Link href="/" className="text-accent hover:underline">Back to home</Link>
      </p>
    </div>
  )
}
