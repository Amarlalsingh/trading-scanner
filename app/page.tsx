'use client'

import { useState, useEffect } from 'react'
import Link from 'next/link'
import { fetchCDN } from './lib/cdn'
import FadeIn from './components/FadeIn'
import CountUp from './components/CountUp'

interface TrackRecord {
  summary: { total_signals: number; wins: number; losses: number; win_rate: number; avg_return: number; closed: number; open: number }
  by_pattern: Record<string, { total: number; win_rate: number; avg_return: number }>
}
interface Breadth { above_50_pct: number; above_200_pct: number; new_52w_highs: number; new_52w_lows: number; hl_ratio: number; advancing?: number; declining?: number }

function regimeLabel(b: Breadth): { text: string; color: string } {
  const hl = b.hl_ratio ?? 0, p50 = b.above_50_pct
  if (hl >= 2 && p50 >= 55) return { text: 'STRONG', color: 'text-bull' }
  if (hl >= 1 && p50 >= 45) return { text: 'HEALTHY', color: 'text-bull/70' }
  if (p50 >= 35) return { text: 'MIXED', color: 'text-yellow-400' }
  return { text: 'WEAK', color: 'text-bear' }
}

const PATTERNS = [
  { name: 'Cup & Handle', icon: '☕', desc: 'Rounded base with pullback handle' },
  { name: 'Bull Flag', icon: '🚩', desc: 'Strong rally + tight consolidation' },
  { name: '52W Breakout', icon: '🚀', desc: 'Breaking above yearly highs' },
  { name: 'EMA Surfer', icon: '🏄', desc: 'Riding moving average support' },
  { name: 'Trendline Break', icon: '📐', desc: 'Breaking key resistance/support' },
  { name: 'Bear Flag', icon: '🐻', desc: 'Bearish continuation pattern' },
]

export default function Landing() {
  const [track, setTrack] = useState<TrackRecord | null>(null)
  const [breadth, setBreadth] = useState<Breadth | null>(null)
  const [signalCount, setSignalCount] = useState(0)

  useEffect(() => {
    Promise.all([
      fetchCDN<TrackRecord>('api/track_record.json').catch(() => null),
      fetchCDN<any[]>('api/market.json').catch(() => []),
      fetchCDN<any[]>('api/signals.json').catch(() => []),
    ]).then(([tr, market, signals]) => {
      if (tr) setTrack(tr)
      const b = market?.find((r: any) => r.sector === '_breadth')
      if (b) setBreadth(b.data)
      setSignalCount(signals?.length || 0)
    })
  }, [])

  const regime = breadth ? regimeLabel(breadth) : null
  const topPatterns = track ? Object.entries(track.by_pattern)
    .filter(([, v]) => v.total >= 5)
    .sort((a, b) => b[1].win_rate - a[1].win_rate)
    .slice(0, 4) : []

  return (
    <div className="min-h-screen overflow-x-hidden">
      {/* Hero */}
      <section className="relative px-4 pt-16 pb-20 md:pt-24 md:pb-28 text-center overflow-hidden">
        {/* Subtle gradient bg */}
        <div className="absolute inset-0 bg-gradient-to-b from-accent/5 via-transparent to-transparent pointer-events-none" />

        <div className="relative max-w-3xl mx-auto">
          {/* Live regime badge */}
          {regime && (
            <div className="animate-slide-up stagger-1 inline-flex items-center gap-2 px-3 py-1.5 rounded-full border border-[var(--border)] bg-[var(--surface)] mb-6">
              <span className="w-2 h-2 rounded-full bg-bull animate-pulse" />
              <span className="text-label text-[var(--text-muted)]">Market Regime:</span>
              <span className={`text-label font-bold ${regime.color}`}>{regime.text}</span>
            </div>
          )}

          <h1 className="animate-slide-up stagger-2 text-3xl md:text-5xl font-bold tracking-tight mb-4 leading-tight">
            Automated Pattern Scanner{' '}
            <span className="bg-gradient-to-r from-bull to-accent bg-clip-text text-transparent animate-gradient">
              for NSE Stocks
            </span>
          </h1>

          <p className="animate-slide-up stagger-3 text-body md:text-title text-[var(--text-muted)] max-w-xl mx-auto mb-8">
            Detects breakouts, cup & handles, trendline breaks, and EMA surfer setups across 3,000+ stocks daily. 
            Get alerts on Telegram before the crowd.
          </p>

          <div className="animate-slide-up stagger-4 flex flex-col sm:flex-row items-center justify-center gap-3 mb-12">
            <Link href="/scan"
              className="px-6 py-3 rounded-xl bg-accent text-white font-semibold text-body hover:bg-accent/90 transition shadow-lg shadow-accent/20">
              Open Scanner →
            </Link>
            <a href="https://t.me/ScanToTrade" target="_blank" rel="noopener"
              className="px-6 py-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] font-semibold text-body hover:border-accent/30 transition">
              📢 Join Telegram
            </a>
          </div>

          {/* Live stats */}
          <div className="animate-slide-up stagger-5 grid grid-cols-2 sm:grid-cols-4 gap-3 max-w-lg mx-auto">
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3 animate-pulse-glow">
              <div className="text-xl md:text-2xl font-bold font-mono text-accent">
                <CountUp to={signalCount || 100} suffix="+" />
              </div>
              <div className="text-label text-[var(--text-muted)]">Active Signals</div>
            </div>
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
              <div className="text-xl md:text-2xl font-bold font-mono">3,000+</div>
              <div className="text-label text-[var(--text-muted)]">Stocks Scanned</div>
            </div>
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
              <div className="text-xl md:text-2xl font-bold font-mono">
                {track ? <CountUp to={track.summary.win_rate} suffix="%" /> : '—'}
              </div>
              <div className="text-label text-[var(--text-muted)]">Win Rate</div>
            </div>
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
              <div className="text-xl md:text-2xl font-bold font-mono">5 PM</div>
              <div className="text-label text-[var(--text-muted)]">Daily Alerts</div>
            </div>
          </div>
        </div>
      </section>

      {/* What we detect */}
      <section className="px-4 py-16 max-w-4xl mx-auto">
        <FadeIn>
          <h2 className="text-xl md:text-2xl font-bold text-center mb-10">What We Detect</h2>
        </FadeIn>
        <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
          {PATTERNS.map((p, i) => (
            <FadeIn key={p.name} delay={i * 60}>
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 hover:border-accent/20 transition card-glow">
                <div className="text-2xl mb-2 animate-float" style={{ animationDelay: `${i * 0.3}s` }}>{p.icon}</div>
                <div className="text-body font-semibold mb-1">{p.name}</div>
                <div className="text-label text-[var(--text-muted)]">{p.desc}</div>
              </div>
            </FadeIn>
          ))}
        </div>
      </section>

      {/* Track record */}
      {track && track.summary.closed > 0 && (
        <section className="px-4 py-16 max-w-4xl mx-auto">
          <FadeIn>
            <h2 className="text-xl md:text-2xl font-bold text-center mb-2">Track Record</h2>
            <p className="text-body text-[var(--text-muted)] text-center mb-8">Every signal tracked. No cherry-picking.</p>
          </FadeIn>

          <FadeIn delay={100}>
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 mb-6">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-center">
                <div>
                  <div className="text-2xl font-bold font-mono"><CountUp to={track.summary.closed} /></div>
                  <div className="text-label text-[var(--text-muted)]">Signals Closed</div>
                </div>
                <div>
                  <div className={`text-2xl font-bold font-mono ${track.summary.win_rate >= 50 ? 'text-bull' : 'text-bear'}`}>
                    <CountUp to={track.summary.win_rate} suffix="%" />
                  </div>
                  <div className="text-label text-[var(--text-muted)]">Win Rate</div>
                </div>
                <div>
                  <div className="text-2xl font-bold font-mono text-bull"><CountUp to={track.summary.wins} /></div>
                  <div className="text-label text-[var(--text-muted)]">Targets Hit</div>
                </div>
                <div>
                  <div className="text-2xl font-bold font-mono text-bear"><CountUp to={track.summary.losses} /></div>
                  <div className="text-label text-[var(--text-muted)]">Stopped Out</div>
                </div>
              </div>

              {/* Win/loss bar */}
              <div className="mt-4 h-3 bg-[var(--surface-light)] rounded-full overflow-hidden flex">
                <div className="h-full bg-bull/70 rounded-l-full" style={{ width: `${track.summary.wins / track.summary.closed * 100}%` }} />
                <div className="h-full bg-bear/70 rounded-r-full" style={{ width: `${track.summary.losses / track.summary.closed * 100}%` }} />
              </div>
            </div>
          </FadeIn>

          {/* Top patterns */}
          {topPatterns.length > 0 && (
            <FadeIn delay={200}>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                {topPatterns.map(([name, stat]) => (
                  <div key={name} className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3 text-center">
                    <div className="text-body font-semibold mb-1">{name}</div>
                    <div className={`text-title font-bold font-mono ${stat.win_rate >= 50 ? 'text-bull' : 'text-bear'}`}>{stat.win_rate}%</div>
                    <div className="text-label text-[var(--text-muted)]">{stat.total} signals</div>
                  </div>
                ))}
              </div>
            </FadeIn>
          )}

          <FadeIn delay={300}>
            <div className="text-center mt-6">
              <Link href="/track-record" className="text-accent text-body hover:underline">View full track record →</Link>
            </div>
          </FadeIn>
        </section>
      )}

      {/* Live breadth */}
      {breadth && (
        <section className="px-4 py-16 max-w-4xl mx-auto">
          <FadeIn>
            <h2 className="text-xl md:text-2xl font-bold text-center mb-8">Market Breadth — Live</h2>
          </FadeIn>
          <FadeIn delay={100}>
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 max-w-md mx-auto">
              <div className="space-y-3">
                {[
                  { label: 'Above 200 SMA', pct: breadth.above_200_pct },
                  { label: 'Above 50 SMA', pct: breadth.above_50_pct },
                ].map(g => (
                  <div key={g.label}>
                    <div className="flex justify-between text-body mb-1">
                      <span className="text-[var(--text-muted)]">{g.label}</span>
                      <span className="font-mono font-semibold"><CountUp to={g.pct} suffix="%" /></span>
                    </div>
                    <div className="h-2 bg-[var(--surface-light)] rounded-full overflow-hidden">
                      <div className={`h-full rounded-full transition-all duration-1000 ${g.pct >= 55 ? 'bg-bull/70' : g.pct >= 40 ? 'bg-yellow-400/70' : 'bg-bear/70'}`}
                        style={{ width: `${g.pct}%` }} />
                    </div>
                  </div>
                ))}
                <div className="flex justify-between text-body pt-2 border-t border-[var(--border)]">
                  <span className="text-bull">{breadth.new_52w_highs} new highs</span>
                  <span className="text-bear">{breadth.new_52w_lows} new lows</span>
                </div>
              </div>
            </div>
          </FadeIn>
        </section>
      )}

      {/* CTA */}
      <section className="px-4 py-20 text-center">
        <FadeIn>
          <div className="max-w-md mx-auto rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-8 animate-pulse-glow">
            <h2 className="text-xl font-bold mb-2">Get Daily Alerts</h2>
            <p className="text-body text-[var(--text-muted)] mb-6">
              Breakout signals delivered to your Telegram every evening after market close.
            </p>
            <a href="https://t.me/ScanToTrade" target="_blank" rel="noopener"
              className="inline-block px-6 py-3 rounded-xl bg-[#2AABEE] text-white font-semibold text-body hover:bg-[#2AABEE]/90 transition">
              📢 Join @ScanToTrade
            </a>
            <div className="mt-4">
              <Link href="/scan" className="text-accent text-body hover:underline">or explore the scanner →</Link>
            </div>
          </div>
        </FadeIn>
      </section>

      {/* Footer */}
      <footer className="px-4 py-8 text-center text-label text-[var(--text-muted)] border-t border-[var(--border)]">
        <p>Built for Indian traders · Data from NSE · Not financial advice</p>
      </footer>
    </div>
  )
}
