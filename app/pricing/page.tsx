'use client'
import { useState } from 'react'
import Link from 'next/link'
import { PAYWALL_ENABLED } from '../lib/paywall'

const MONTHLY_PRICE = 399
const ANNUAL_PRICE = 299  // per month, billed annually
const ANNUAL_TOTAL = ANNUAL_PRICE * 12
const ANNUAL_SAVINGS = MONTHLY_PRICE * 12 - ANNUAL_TOTAL

const COMPARE = [
  { feature: 'Full scanner — 3,000+ NSE stocks', free: true, pro: true },
  { feature: 'All patterns incl. Harmonic (Gartley, Bat, Butterfly, Crab)', free: true, pro: true },
  { feature: 'Market breadth & sector rotation dashboard', free: true, pro: true },
  { feature: 'Earnings intelligence — result history & concall analysis', free: true, pro: true },
  { feature: 'Track record — full signal history with outcomes', free: true, pro: true },
  { feature: 'Watchlist size', free: '10 stocks', pro: 'Unlimited' },
  { feature: 'Telegram alerts', free: 'Signal of the Day', pro: 'All breakouts + chart images' },
  { feature: 'Relative strength ranking', free: 'Top 20', pro: 'All 3,000+ stocks' },
  { feature: 'Weekly performance digest', free: false, pro: true },
]

export default function PricingPage() {
  const [billing, setBilling] = useState<'monthly' | 'annual'>('annual')
  const price = billing === 'annual' ? ANNUAL_PRICE : MONTHLY_PRICE

  return (
    <div className="max-w-2xl mx-auto px-4 py-10 h-[calc(100vh-48px)] overflow-y-auto scrollbar-hide">
      {/* Hero */}
      <div className="text-center mb-8">
        <h1 className="text-2xl font-bold mb-2">Free to use. Pro when you're ready.</h1>
        <p className="text-[var(--text-muted)] text-sm max-w-md mx-auto">
          The scanner is free forever. Pro unlocks unlimited watchlist, all Telegram alerts, and full relative strength data.
        </p>
      </div>

      {/* Billing toggle */}
      <div className="flex items-center justify-center gap-3 mb-6">
        <div className="flex bg-[var(--surface)] rounded-lg p-0.5 border border-[var(--border)]">
          <button onClick={() => setBilling('monthly')}
            className={`px-4 py-1.5 rounded-md text-sm font-medium transition ${billing === 'monthly' ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'text-[var(--text-muted)]'}`}>
            Monthly
          </button>
          <button onClick={() => setBilling('annual')}
            className={`px-4 py-1.5 rounded-md text-sm font-medium transition flex items-center gap-2 ${billing === 'annual' ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'text-[var(--text-muted)]'}`}>
            Annual
            <span className="text-label px-1.5 py-0.5 rounded-full bg-bull/15 text-bull font-bold">Save ₹{ANNUAL_SAVINGS.toLocaleString()}</span>
          </button>
        </div>
      </div>

      {/* Plan cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-8">
        {/* Free */}
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 flex flex-col">
          <div className="mb-5 flex-1">
            <div className="text-label font-semibold text-[var(--text-muted)] uppercase tracking-widest mb-3">Free</div>
            <div className="flex items-end gap-1 mb-3">
              <span className="text-4xl font-bold">₹0</span>
              <span className="text-[var(--text-muted)] text-sm mb-1.5">/ month</span>
            </div>
            <p className="text-label text-[var(--text-muted)]">Everything you need to find breakouts. No credit card required.</p>
          </div>
          <Link href="/scan"
            className="block w-full text-center px-4 py-2.5 rounded-xl border border-[var(--border)] font-semibold text-sm hover:border-accent/30 transition">
            Open Scanner →
          </Link>
        </div>

        {/* Pro */}
        <div className="rounded-2xl border-2 border-accent/40 bg-accent/[0.03] p-6 flex flex-col relative">
          <div className="mb-5 flex-1">
            <div className="text-label font-semibold text-accent uppercase tracking-widest mb-3">Pro</div>
            <div className="flex items-end gap-1 mb-1">
              <span className="text-4xl font-bold">₹{price}</span>
              <span className="text-[var(--text-muted)] text-sm mb-1.5">/ month</span>
            </div>
            {billing === 'annual' && (
              <p className="text-label text-[var(--text-muted)] mb-1">
                Billed ₹{ANNUAL_TOTAL.toLocaleString()} / year
                <span className="ml-2 text-bull font-medium">Save ₹{ANNUAL_SAVINGS.toLocaleString()}</span>
              </p>
            )}
            <p className="text-label text-[var(--text-muted)] mt-2">Cancel anytime. No lock-in.</p>
          </div>
          {PAYWALL_ENABLED ? (
            <button className="block w-full text-center px-4 py-2.5 rounded-xl bg-accent text-white font-semibold text-sm hover:bg-accent/90 transition">
              Upgrade to Pro
            </button>
          ) : (
            <a href="https://t.me/ScanToTrade" target="_blank" rel="noopener"
              className="block w-full text-center px-4 py-2.5 rounded-xl bg-accent text-white font-semibold text-sm hover:bg-accent/90 transition">
              Join waitlist — get 1 month free
            </a>
          )}
        </div>
      </div>

      {/* Comparison table */}
      <div className="rounded-xl border border-[var(--border)] overflow-hidden mb-8">
        <div className="grid grid-cols-3 px-4 py-2.5 bg-[var(--surface)] border-b border-[var(--border)]">
          <div className="text-label font-semibold text-[var(--text-muted)]">Feature</div>
          <div className="text-label font-semibold text-center text-[var(--text-muted)]">Free</div>
          <div className="text-label font-semibold text-center text-accent">Pro</div>
        </div>
        {COMPARE.map((row, i) => (
          <div key={i} className={`grid grid-cols-3 px-4 py-2.5 text-label border-b border-[var(--border)]/40 last:border-0 ${i % 2 === 0 ? '' : 'bg-[var(--surface)]/40'}`}>
            <div className="text-[var(--text-muted)] pr-3">{row.feature}</div>
            <div className="text-center">
              {row.free === true ? <span className="text-bull">✓</span>
                : row.free === false ? <span className="text-[var(--text-muted)] opacity-30">—</span>
                : <span className="text-[var(--text-muted)] text-[10px]">{row.free}</span>}
            </div>
            <div className="text-center">
              {row.pro === true ? <span className="text-bull">✓</span>
                : row.pro === false ? <span className="text-[var(--text-muted)] opacity-30">—</span>
                : <span className="text-accent font-medium text-[10px]">{row.pro}</span>}
            </div>
          </div>
        ))}
      </div>

      {/* FAQ */}
      <div className="space-y-2 mb-8">
        <div className="text-body font-semibold mb-3">Common questions</div>
        {[
          { q: `Why ₹${ANNUAL_PRICE}/month?`, a: 'A single trade from our signals typically returns 5-15%. At this price, one good trade covers 6+ months of Pro.' },
          { q: 'What\'s the difference between monthly and annual?', a: `Annual billing saves you ₹${ANNUAL_SAVINGS.toLocaleString()} per year. Same features, just billed upfront for 12 months.` },
          { q: 'Can I cancel anytime?', a: 'Yes. Monthly plans cancel before next billing date. Annual plans are non-refundable after 14 days.' },
          { q: 'What payment methods?', a: 'UPI, credit/debit cards, net banking — all via Razorpay.' },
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

const COMPARE = [
  { feature: 'Full scanner — 3,000+ NSE stocks', free: true, pro: true },
  { feature: 'All patterns incl. Harmonic (Gartley, Bat, Butterfly, Crab)', free: true, pro: true },
  { feature: 'Market breadth & sector rotation dashboard', free: true, pro: true },
  { feature: 'Earnings intelligence — result history & concall analysis', free: true, pro: true },
  { feature: 'Track record — full signal history with outcomes', free: true, pro: true },
  { feature: 'Watchlist size', free: '10 stocks', pro: 'Unlimited' },
  { feature: 'Telegram alerts', free: 'Signal of the Day', pro: 'All breakouts + chart images' },
  { feature: 'Relative strength ranking', free: 'Top 20', pro: 'All 3,000+ stocks' },
  { feature: 'Weekly performance digest', free: false, pro: true },
]

export default function PricingPage() {
  return (
    <div className="max-w-2xl mx-auto px-4 py-10 h-[calc(100vh-48px)] overflow-y-auto scrollbar-hide">
      {/* Hero */}
      <div className="text-center mb-10">
        <h1 className="text-2xl font-bold mb-2">Free to use. Pro when you're ready.</h1>
        <p className="text-[var(--text-muted)] text-sm max-w-md mx-auto">
          The scanner is free forever. Pro unlocks unlimited watchlist, all Telegram alerts, and full relative strength data.
        </p>
      </div>

      {/* Plan cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-8">
        {/* Free */}
        <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-6 flex flex-col">
          <div className="mb-5 flex-1">
            <div className="text-label font-semibold text-[var(--text-muted)] uppercase tracking-widest mb-3">Free</div>
            <div className="flex items-end gap-1 mb-3">
              <span className="text-4xl font-bold">₹0</span>
              <span className="text-[var(--text-muted)] text-sm mb-1.5">/ month</span>
            </div>
            <p className="text-label text-[var(--text-muted)]">Everything you need to find breakouts. No credit card, no signup required.</p>
          </div>
          <Link href="/scan"
            className="block w-full text-center px-4 py-2.5 rounded-xl border border-[var(--border)] font-semibold text-sm hover:border-accent/30 transition">
            Open Scanner →
          </Link>
        </div>

        {/* Pro */}
        <div className="rounded-2xl border-2 border-accent/40 bg-accent/[0.03] p-6 flex flex-col relative">
          <div className="mb-5 flex-1">
            <div className="text-label font-semibold text-accent uppercase tracking-widest mb-3">Pro</div>
            <div className="flex items-end gap-1 mb-1">
              <span className="text-4xl font-bold">₹{PRO_PRICE_INR}</span>
              <span className="text-[var(--text-muted)] text-sm mb-1.5">/ month</span>
            </div>
            <p className="text-label text-[var(--text-muted)] mb-3">One good trade pays for 6 months.</p>
            <p className="text-label text-[var(--text-muted)]">Cancel anytime. No lock-in.</p>
          </div>
          {PAYWALL_ENABLED ? (
            <button className="block w-full text-center px-4 py-2.5 rounded-xl bg-accent text-white font-semibold text-sm hover:bg-accent/90 transition">
              Upgrade to Pro
            </button>
          ) : (
            <a href="https://t.me/ScanToTrade" target="_blank" rel="noopener"
              className="block w-full text-center px-4 py-2.5 rounded-xl bg-accent text-white font-semibold text-sm hover:bg-accent/90 transition">
              Join waitlist — get 1 month free
            </a>
          )}
        </div>
      </div>

      {/* Comparison table */}
      <div className="rounded-xl border border-[var(--border)] overflow-hidden mb-8">
        <div className="grid grid-cols-3 px-4 py-2.5 bg-[var(--surface)] border-b border-[var(--border)]">
          <div className="text-label font-semibold text-[var(--text-muted)] col-span-1">Feature</div>
          <div className="text-label font-semibold text-center text-[var(--text-muted)]">Free</div>
          <div className="text-label font-semibold text-center text-accent">Pro</div>
        </div>
        {COMPARE.map((row, i) => (
          <div key={i} className={`grid grid-cols-3 px-4 py-2.5 text-label border-b border-[var(--border)]/40 last:border-0 ${i % 2 === 0 ? '' : 'bg-[var(--surface)]/40'}`}>
            <div className="text-[var(--text-muted)] pr-3 col-span-1">{row.feature}</div>
            <div className="text-center">
              {row.free === true ? <span className="text-bull">✓</span>
                : row.free === false ? <span className="text-[var(--text-muted)] opacity-30">—</span>
                : <span className="text-[var(--text-muted)] text-[10px]">{row.free}</span>}
            </div>
            <div className="text-center">
              {row.pro === true ? <span className="text-bull">✓</span>
                : row.pro === false ? <span className="text-[var(--text-muted)] opacity-30">—</span>
                : <span className="text-accent font-medium text-[10px]">{row.pro}</span>}
            </div>
          </div>
        ))}
      </div>

      {/* FAQ */}
      <div className="space-y-2 mb-8">
        <div className="text-body font-semibold mb-3">Common questions</div>
        {[
          { q: 'Why ₹299/month?', a: 'A single trade from our signals typically returns 5-15%. At ₹299/month, one good trade covers 6+ months of Pro.' },
          { q: 'Can I cancel anytime?', a: 'Yes. Cancel before your next billing date and you won\'t be charged again. No questions asked.' },
          { q: 'What payment methods?', a: 'UPI, credit/debit cards, net banking — all via Razorpay.' },
          { q: 'Is the free plan really free?', a: 'Yes, forever. We don\'t hide features behind a paywall to force upgrades. Pro is for traders who want more alerts and data.' },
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
