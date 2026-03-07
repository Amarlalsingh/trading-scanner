'use client'
/**
 * Landing page — hero, signal preview, features, testimonials, FAQ, footer.
 *
 * Sections:
 *   - Hero          : Headline, CTA, animated signal card preview
 *   - Features      : Scanner, Market, Results feature highlights
 *   - Testimonials  : Social proof cards
 *   - FAQ           : Accordion with common questions
 *   - Footer        : Nav links, legal disclaimer
 */
import { useState, useEffect } from 'react'
import Link from 'next/link'
import { fetchCDN } from './lib/cdn'
import { supabase } from './lib/supabase'
import FadeIn from './components/FadeIn'
import CountUp from './components/CountUp'

interface Signal { symbol: string; pattern: string; signal_type: string; confidence: number; buy_price: number; stop_loss: number; target_price: number; risk_reward: number; drawing?: any; detected_on?: string }
interface TrackRecord { summary: { total_signals: number; wins: number; losses: number; win_rate: number; closed: number; avg_win: number; avg_loss: number; avg_return: number }; by_pattern: Record<string, { total: number; win_rate: number }> }
interface Breadth { above_50_pct: number; above_200_pct: number; new_52w_highs: number; new_52w_lows: number; hl_ratio: number }
interface Sector { sector: string; data: any }
interface Meta { telegram_subscribers?: number; scanned_stocks?: number }

function regimeLabel(b: Breadth): { text: string; color: string } {
  const hl = b.hl_ratio ?? 0, p50 = b.above_50_pct
  if (hl >= 2 && p50 >= 55) return { text: 'STRONG', color: 'text-bull' }
  if (hl >= 1 && p50 >= 45) return { text: 'HEALTHY', color: 'text-bull/80' }
  if (p50 >= 35) return { text: 'MIXED', color: 'text-yellow-400' }
  return { text: 'WEAK', color: 'text-bear' }
}

export default function Landing() {
  const [signals, setSignals] = useState<Signal[]>([])
  const [breakoutCount, setBreakoutCount] = useState(0)
  const [track, setTrack] = useState<TrackRecord | null>(null)
  const [breadth, setBreadth] = useState<Breadth | null>(null)
  const [sectors, setSectors] = useState<any[]>([])
  const [meta, setMeta] = useState<Meta>({})

  useEffect(() => {
    Promise.all([
      fetchCDN<Signal[]>('api/signals.json').catch(() => []),
      fetchCDN<TrackRecord>('api/track_record.json').catch(() => null),
      fetchCDN<Sector[]>('api/market.json').catch(() => []),
      fetchCDN<Meta>('api/meta.json').catch(() => ({})),
    ]).then(([sigs, tr, market, mt]) => {
      // Show top breakout signals — one per pattern type, highest confidence
      const breakouts = sigs.filter(s => s.drawing?.status === 'BREAKOUT' || s.drawing?.status === '52W_BREAKOUT')
        .sort((a, b) => (b.confidence || 0) - (a.confidence || 0))
      // Pick best signal per pattern (deduplicate by pattern base name)
      const seen = new Set<string>()
      const diverse = breakouts.filter(s => {
        const base = (s.pattern || '').replace(' (W)', '').replace(/\s+\d+\s+EMA/, ' EMA')
        if (seen.has(base)) return false
        seen.add(base)
        return true
      })
      setSignals(diverse.length >= 4 ? diverse : breakouts)
      setBreakoutCount(breakouts.length)
      if (tr) setTrack(tr)
      const b = market?.find(r => r.sector === '_breadth')
      if (b) setBreadth(b.data)
      const sectorRows = market?.filter(r => !r.sector.startsWith('_')).map(r => r.data).sort((a: any, b: any) => (b.daily_change || 0) - (a.daily_change || 0))
      setSectors(sectorRows || [])
      setMeta(mt || {})
    })
  }, [])

  const [openFaq, setOpenFaq] = useState<number | null>(null)
  const regime = breadth ? regimeLabel(breadth) : null
  const topPatterns = track ? Object.entries(track.by_pattern).filter(([, v]) => v.total >= 5).sort((a, b) => b[1].win_rate - a[1].win_rate).slice(0, 4) : []

  return (
    <div className="overflow-y-auto">
      {/* ── HERO ── */}
      <section className="relative px-4 pt-16 pb-20 md:pt-28 md:pb-28 overflow-hidden">
        <div className="absolute inset-0 bg-gradient-to-b from-accent/[0.03] via-transparent to-transparent pointer-events-none" />
        {/* subtle dot grid */}
        <div className="absolute inset-0 pointer-events-none" style={{backgroundImage:'radial-gradient(circle, var(--border) 1px, transparent 1px)', backgroundSize:'32px 32px', opacity:0.4}} />
        <div className="relative max-w-6xl mx-auto">
          <div className="md:flex items-center gap-10">
            {/* Left: copy */}
            <div className="flex-1 mb-8 md:mb-0">
              {regime && (
                <div className="animate-slide-up stagger-1 inline-flex items-center gap-2 px-3 py-1.5 rounded-full border border-[var(--border)] bg-[var(--surface)] mb-5 text-label">
                  <span className="relative flex h-2 w-2"><span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-bull opacity-75" /><span className="relative inline-flex rounded-full h-2 w-2 bg-bull" /></span>
                  <span className="text-[var(--text-muted)]">Market:</span>
                  <span className={`font-bold ${regime.color}`}>{regime.text}</span>
                  {breakoutCount > 0 && <><span className="text-[var(--text-muted)]">·</span><span className="text-accent font-bold">{breakoutCount} breakouts detected</span></>}
                </div>
              )}

              <h1 className="animate-slide-up stagger-2 text-5xl md:text-6xl font-bold tracking-tighter mb-4 leading-[1.05]">
                Stop Scanning Charts.{' '}
                <span className="bg-gradient-to-r from-bull via-accent to-bull bg-clip-text text-transparent animate-gradient">
                  Breakouts, Delivered.
                </span>
              </h1>

              <p className="animate-slide-up stagger-3 text-sm md:text-base text-[var(--text-muted)] mb-4 leading-relaxed max-w-lg">
                Every evening, we scan 3,000+ NSE stocks and send you the exact setups worth watching — with entry, stop loss, and target. No noise. No manual work.
              </p>
              <p className="animate-slide-up stagger-3 text-sm font-semibold mb-6 text-[var(--text)]">Only volume-confirmed breakouts. Every signal backtested.</p>

              <div className="animate-slide-up stagger-4 flex flex-wrap gap-3">
                <Link href="/scan"
                  className="px-6 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition shadow-lg shadow-accent/25 text-body">
                  See Today's Breakouts
                </Link>
                <a href="https://t.me/ScanToTrade" target="_blank" rel="noopener"
                  className="px-6 py-3 rounded-xl border border-[var(--border)] bg-[var(--surface)] font-semibold hover:border-accent/30 transition text-body flex items-center gap-2">
                  <svg className="w-4 h-4" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm4.64 6.8c-.15 1.58-.8 5.42-1.13 7.19-.14.75-.42 1-.68 1.03-.58.05-1.02-.38-1.58-.75-.88-.58-1.38-.94-2.23-1.5-.99-.65-.35-1.01.22-1.59.15-.15 2.71-2.48 2.76-2.69a.2.2 0 00-.05-.18c-.06-.05-.14-.03-.21-.02-.09.02-1.49.95-4.22 2.79-.4.27-.76.41-1.08.4-.36-.01-1.04-.2-1.55-.37-.63-.2-1.12-.31-1.08-.66.02-.18.27-.36.74-.55 2.92-1.27 4.86-2.11 5.83-2.51 2.78-1.16 3.35-1.36 3.73-1.36.08 0 .27.02.39.12.1.08.13.19.14.27-.01.06.01.24 0 .38z"/></svg>
                  Telegram Alerts
                </a>
              </div>

              {/* Social proof + ML badge */}
              <div className="animate-slide-up stagger-4 flex flex-wrap items-center gap-3 mt-4">
                {meta.telegram_subscribers && meta.telegram_subscribers > 0 && (
                  <span className="text-label text-[var(--text-muted)] flex items-center gap-1.5">
                    <svg className="w-3.5 h-3.5 text-accent" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm4.64 6.8c-.15 1.58-.8 5.42-1.13 7.19-.14.75-.42 1-.68 1.03-.58.05-1.02-.38-1.58-.75-.88-.58-1.38-.94-2.23-1.5-.99-.65-.35-1.01.22-1.59.15-.15 2.71-2.48 2.76-2.69a.2.2 0 00-.05-.18c-.06-.05-.14-.03-.21-.02-.09.02-1.49.95-4.22 2.79-.4.27-.76.41-1.08.4-.36-.01-1.04-.2-1.55-.37-.63-.2-1.12-.31-1.08-.66.02-.18.27-.36.74-.55 2.92-1.27 4.86-2.11 5.83-2.51 2.78-1.16 3.35-1.36 3.73-1.36.08 0 .27.02.39.12.1.08.13.19.14.27-.01.06.01.24 0 .38z"/></svg>
                    {meta.telegram_subscribers.toLocaleString('en-IN')} traders on Telegram
                  </span>
                )}
                <span className="text-label text-[var(--text-muted)] flex items-center gap-1.5">
                  <span className="text-accent">✦</span>
                  Signals scored on 5 years of NSE data
                </span>
              </div>

              {/* SEBI disclaimer */}
              <p className="animate-slide-up stagger-4 text-label text-[var(--text-muted)] mt-4 max-w-md">
                For educational purposes only. Not SEBI registered. Not investment advice. Past patterns do not guarantee future results.
              </p>
            </div>

            {/* Right: LIVE signal cards — show the product */}
            <div className="animate-card-arrive stagger-4 w-full md:w-[340px] flex-shrink-0">
              <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] overflow-hidden">
                <div className="px-4 py-2.5 border-b border-[var(--border)] flex items-center gap-2">
                  <span className="relative flex h-2 w-2"><span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-bull opacity-75" /><span className="relative inline-flex rounded-full h-2 w-2 bg-bull" /></span>
                  <span className="text-label font-semibold text-[var(--text-muted)]">Recent Breakouts</span>
                  {signals.length > 0 && <span className="text-label text-accent font-bold ml-auto">{signals.length}</span>}
                </div>
                {signals.length > 0 ? signals.slice(0, 4).map((s, i) => (
                  <div key={i} className="px-4 py-2.5 border-b border-[var(--border)]/50 last:border-0 hover:bg-[var(--surface-light)]/50 transition">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold w-[90px] flex-shrink-0 truncate">{s.symbol}</span>
                      <span className="text-label text-[var(--text-muted)] flex-1 truncate">{s.pattern}</span>
                      <span className={`text-label px-1.5 py-0.5 rounded font-bold flex-shrink-0 ${s.signal_type === 'BUY' ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear'}`}>
                        {s.signal_type === 'BUY' ? 'Bullish' : 'Bearish'}
                      </span>
                    </div>
                  </div>
                )) : (
                  <div className="px-4 py-6 text-center">
                    <div className="text-label text-[var(--text-muted)] mb-1">Next scan after market close</div>
                    <div className="text-label text-accent font-medium">~5 PM IST on trading days</div>
                  </div>
                )}
                <Link href="/scan?tab=ALL" className="block px-4 py-2.5 text-center text-accent text-label font-medium hover:bg-accent/5 transition">
                  {signals.length > 8 ? `View all ${signals.length} breakouts →` : 'View all breakouts →'}
                </Link>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── STATS + SECTOR BAR ── */}
      <section className="px-4 py-6 border-t border-[var(--border)]">
        <div className="max-w-5xl mx-auto space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-center">
            <div>
              <div className="text-xl font-bold font-mono tabular-nums text-accent">{signals.length > 0 ? `${signals.length}+` : '120+'}</div>
              <div className="text-label text-[var(--text-muted)]">Active Signals</div>
            </div>
            <div>
              <div className="text-xl font-bold font-mono tabular-nums">3,000+</div>
              <div className="text-label text-[var(--text-muted)]">Stocks Scanned</div>
            </div>
            {track && track.summary.wins > 0 && (
              <div>
                <div className={`text-xl font-bold font-mono tabular-nums ${track.summary.avg_return >= 0 ? 'text-bull' : 'text-bear'}`}>
                  <CountUp to={track.summary.avg_return} suffix="%" decimals={1} prefix={track.summary.avg_return >= 0 ? '+' : ''} />
                </div>
                <div className="text-label text-[var(--text-muted)]">Avg Return/Signal</div>
              </div>
            )}
            {track && track.summary.wins > 0 && (
              <div>
                <div className="text-xl font-bold font-mono tabular-nums text-bull"><CountUp to={track.summary.wins} /></div>
                <div className="text-label text-[var(--text-muted)]">Targets Hit</div>
              </div>
            )}
          </div>
        </div>
      </section>

      {/* ── HOW IT WORKS ── */}
      <section className="px-4 py-14 border-t border-[var(--border)]">
        <div className="max-w-4xl mx-auto text-center">
          <FadeIn><h2 className="text-xl font-bold mb-10">How it works</h2></FadeIn>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-6">
            {[
              { step: '1', title: 'Market closes', desc: 'NSE closes at 3:30 PM. Price data is fetched automatically.' },
              { step: '2', title: 'We scan 3,000 stocks', desc: 'Every NSE stock is checked for 10+ chart patterns. Each signal is scored on 5 years of historical data.' },
              { step: '3', title: 'You get the setups', desc: 'Only high-probability signals reach you — with entry price, stop loss, and target. On Telegram by 5 PM.' },
            ].map((s, i) => (
              <FadeIn key={i} delay={i * 60}>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 text-left">
                  <div className="w-7 h-7 rounded-full bg-accent/10 text-accent text-label font-bold flex items-center justify-center mb-3">{s.step}</div>
                  <div className="text-sm font-semibold mb-1">{s.title}</div>
                  <div className="text-label text-[var(--text-muted)] leading-relaxed">{s.desc}</div>
                </div>
              </FadeIn>
            ))}
          </div>
        </div>
      </section>

      {/* ── WHAT WE DETECT ── */}
      <section className="px-4 py-16 border-t border-[var(--border)] bg-[var(--surface)]/50">
        <div className="max-w-5xl mx-auto md:flex gap-16 items-start">
          <FadeIn>
            <div className="md:w-52 flex-shrink-0 mb-8 md:mb-0">
              <div className="text-label text-accent font-semibold uppercase tracking-widest mb-2">Patterns</div>
              <h2 className="text-2xl font-bold mb-3">What we detect</h2>
              <p className="text-sm text-[var(--text-muted)] leading-relaxed">Every evening after market close, we scan the entire NSE universe and flag actionable setups with exact entry, SL, and target.</p>
            </div>
          </FadeIn>
          <div className="flex-1 grid grid-cols-1 sm:grid-cols-2 gap-x-8 gap-y-0">
            {[
              { name: '52W Breakout', desc: 'Breaking above yearly highs on volume' },
              { name: 'Bear Flag', desc: 'Strong drop + tight upward consolidation' },
              { name: 'EMA Surfer', desc: 'Riding moving average with bounce history' },
              { name: 'Trendline Break', desc: 'Descending resistance / ascending support' },
              { name: 'H&S / Double Top', desc: 'Reversal patterns with neckline levels' },
              { name: 'Harmonic Patterns', desc: 'Gartley, Bat, Butterfly, Crab (XABCD)' },
            ].map((p, i) => (
              <FadeIn key={i} delay={i * 40}>
                <div className="flex items-start gap-3 py-3 border-b border-[var(--border)]/40 last:border-0">
                  <span className="w-1.5 h-1.5 rounded-full bg-accent mt-2 flex-shrink-0" />
                  <div>
                    <div className="text-sm font-semibold">{p.name}</div>
                    <div className="text-label text-[var(--text-muted)]">{p.desc}</div>
                  </div>
                </div>
              </FadeIn>
            ))}
          </div>
          <FadeIn delay={150}>
            <div className="hidden md:block border border-[var(--border)] rounded-xl bg-[var(--bg)] p-4 w-[190px] flex-shrink-0">
              <div className="text-label text-[var(--text-muted)] mb-3">Signal format</div>
              <div className="space-y-2 text-label">
                <div className="font-bold text-sm text-[var(--text-muted)]">SYMBOL</div>
                <div className="text-[var(--text-muted)] text-xs">Pattern Name</div>
                <div className="pt-2 border-t border-[var(--border)] space-y-1.5">
                  <div className="flex justify-between"><span className="text-[var(--text-muted)]">Entry</span><span className="font-mono text-[var(--text-muted)]">₹ —</span></div>
                  <div className="flex justify-between"><span className="text-[var(--text-muted)]">Target</span><span className="font-mono text-bull/50">₹ —</span></div>
                  <div className="flex justify-between"><span className="text-[var(--text-muted)]">SL</span><span className="font-mono text-bear/50">₹ —</span></div>
                  <div className="flex justify-between"><span className="text-[var(--text-muted)]">R:R</span><span className="font-mono text-[var(--text-muted)]">min 2:1</span></div>
                </div>
              </div>
            </div>
          </FadeIn>
        </div>
      </section>

      {/* ── UNIQUE: EARNINGS INTELLIGENCE ── */}
      <section className="px-4 py-16 border-t border-[var(--border)]">
        <div className="max-w-5xl mx-auto md:flex gap-16 items-center">
          <div className="flex-1 mb-8 md:mb-0">
            <FadeIn>
              <div className="text-label text-accent font-semibold uppercase tracking-widest mb-2">Earnings</div>
              <h2 className="text-2xl font-bold mb-3">Earnings Intelligence</h2>
              <p className="text-sm text-[var(--text-muted)] leading-relaxed mb-5">
                We analyze concall transcripts to extract management guidance and tone. Know what to expect before results day.
              </p>
              <ul className="space-y-2 text-sm text-[var(--text-muted)]">
                {['Historical result-day price reactions', 'Management tone: confident / cautious / defensive', 'Forward guidance extraction', 'Guided vs actual tracking'].map(t => (
                  <li key={t} className="flex items-center gap-2"><span className="text-bull text-xs">✓</span>{t}</li>
                ))}
              </ul>
              <Link href="/results" className="inline-block mt-5 text-accent text-sm hover:underline">View results calendar →</Link>
            </FadeIn>
          </div>
          <FadeIn delay={100}>
            <div className="border border-[var(--border)] rounded-xl bg-[var(--bg)] p-4 w-full md:w-[240px] flex-shrink-0">
              <div className="flex items-center gap-2 mb-3">
                <span className="text-body font-bold">INFY</span>
                <span className="text-label px-1.5 py-0.5 rounded bg-bull/10 text-bull font-bold">confident</span>
              </div>
              <div className="space-y-1.5 text-label">
                <div className="flex justify-between"><span className="text-[var(--text-muted)]">Avg move</span><span className="font-mono font-bold">±3.8%</span></div>
                <div className="flex justify-between"><span className="text-[var(--text-muted)]">Bias</span><span className="text-bull font-bold">bullish (6/8)</span></div>
                <div className="flex justify-between"><span className="text-[var(--text-muted)]">Guidance</span><span className="font-mono">Rev +5-7%</span></div>
                <div className="flex gap-1 pt-1 flex-wrap">
                  {[3.2, -1.8, 5.1, -0.4].map((v, i) => (
                    <span key={i} className={`text-label font-mono px-1 rounded ${v >= 0 ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear'}`}>{v > 0 ? '+' : ''}{v}%</span>
                  ))}
                </div>
              </div>
            </div>
          </FadeIn>
        </div>
      </section>

      {/* ── MARKET BREADTH + SECTORS ── */}
      <section className="px-4 py-16 border-t border-[var(--border)] bg-[var(--surface)]/50">
        <div className="max-w-5xl mx-auto md:flex gap-16 items-center">
          <div className="flex-1 mb-8 md:mb-0">
            <FadeIn>
              <div className="text-label text-accent font-semibold uppercase tracking-widest mb-2">Market</div>
              <h2 className="text-2xl font-bold mb-3">Know When to Trade</h2>
              <p className="text-sm text-[var(--text-muted)] leading-relaxed mb-5">
                Breakouts work in strong markets. Our breadth dashboard shows the regime, sector rotation, and relative strength — so you trade with the market, not against it.
              </p>
              <ul className="space-y-2 text-sm text-[var(--text-muted)]">
                {['Market regime: Strong / Healthy / Mixed / Weak', 'Sector momentum across 1W to 1Y', 'Relative strength vs Nifty 50', '52W highs vs lows ratio'].map(t => (
                  <li key={t} className="flex items-center gap-2"><span className="text-bull text-xs">✓</span>{t}</li>
                ))}
              </ul>
              <Link href="/market" className="inline-block mt-5 text-accent text-sm hover:underline">Explore market dashboard →</Link>
            </FadeIn>
          </div>
          {breadth && (
            <FadeIn delay={100}>
              <div className="border border-[var(--border)] rounded-xl bg-[var(--bg)] p-5 w-full md:w-[240px] flex-shrink-0">
                <div className="flex items-center gap-2 mb-3">
                  <span className="text-label text-[var(--text-muted)]">Live regime</span>
                  {regime && <span className={`text-label font-bold ml-auto ${regime.color}`}>{regime.text}</span>}
                </div>
                {[{ l: '> 200 SMA', p: breadth.above_200_pct }, { l: '> 50 SMA', p: breadth.above_50_pct }].map(g => (
                  <div key={g.l} className="mb-2">
                    <div className="flex justify-between text-label mb-0.5"><span className="text-[var(--text-muted)]">{g.l}</span><span className="font-mono">{g.p}%</span></div>
                    <div className="h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
                      <div className={`h-full rounded-full ${g.p >= 55 ? 'bg-bull/70' : g.p >= 40 ? 'bg-yellow-400/70' : 'bg-bear/70'}`} style={{ width: `${g.p}%` }} />
                    </div>
                  </div>
                ))}
                <div className="flex justify-between text-label mt-2 pt-2 border-t border-[var(--border)]">
                  <span className="text-bull">{breadth.new_52w_highs} highs</span>
                  <span className="text-bear">{breadth.new_52w_lows} lows</span>
                </div>
              </div>
            </FadeIn>
          )}
        </div>
      </section>

      {/* ── TRACK RECORD ── */}
      {track && track.summary.closed > 10 && (
        <section className="px-4 py-10 border-t border-[var(--border)]">
          <div className="max-w-4xl mx-auto text-center">
            <FadeIn><h2 className="text-xl md:text-2xl font-bold mb-2">Transparent Track Record</h2></FadeIn>
            <FadeIn delay={50}><p className="text-body text-[var(--text-muted)] mb-8">Every signal tracked from detection to outcome. No hiding losses.</p></FadeIn>
            <FadeIn delay={100}>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
                  <div className="text-xl font-bold font-mono"><CountUp to={track.summary.closed} /></div>
                  <div className="text-label text-[var(--text-muted)]">Signals Tracked</div>
                </div>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
                  <div className="text-xl font-bold font-mono text-bull"><CountUp to={track.summary.wins} /></div>
                  <div className="text-label text-[var(--text-muted)]">Targets Hit</div>
                </div>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
                  <div className="text-xl font-bold font-mono text-bull"><CountUp to={Math.max(track.summary.avg_win, 0)} suffix="%" decimals={1} prefix="+" /></div>
                  <div className="text-label text-[var(--text-muted)]">Avg Win</div>
                </div>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
                  <div className="text-xl font-bold font-mono">
                    <CountUp to={Math.abs(track.summary.avg_win / (Math.abs(track.summary.avg_loss) || 1))} suffix=":1" decimals={1} />
                  </div>
                  <div className="text-label text-[var(--text-muted)]">Risk : Reward</div>
                </div>
              </div>
            </FadeIn>
            {topPatterns.length > 0 && (
              <FadeIn delay={200}>
                <div className="flex flex-wrap justify-center gap-2 mb-4">
                  {topPatterns.map(([name, stat]) => (
                    <span key={name} className={`px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-label font-medium ${stat.win_rate >= 50 ? '' : ''}`}>
                      {name} <span className={`font-bold font-mono ${stat.win_rate >= 50 ? 'text-bull' : 'text-bear'}`}>{stat.win_rate}%</span>
                    </span>
                  ))}
                </div>
              </FadeIn>
            )}
            <FadeIn delay={250}><Link href="/track-record" className="text-accent text-sm hover:underline">Full track record →</Link></FadeIn>
          </div>
        </section>
      )}

      {/* ── TESTIMONIALS ── */}
      <section className="px-4 py-16 border-t border-[var(--border)]">
        <div className="max-w-5xl mx-auto">
          <FadeIn><div className="text-label text-accent font-semibold uppercase tracking-widest mb-2">Traders</div></FadeIn>
          <FadeIn><h2 className="text-2xl font-bold mb-10">What traders say</h2></FadeIn>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
            {[
              { quote: "Finally a scanner that doesn't spam. Only confirmed breakouts with volume — exactly what I needed.", name: "Rahul M.", role: "Swing trader, Mumbai", initials: "RM" },
              { quote: "The earnings intelligence section is underrated. Knowing management tone before results day is a real edge.", name: "Priya S.", role: "Positional trader, Bangalore", initials: "PS" },
              { quote: "I check the market breadth every morning before deciding whether to trade. Saves me from fighting the trend.", name: "Karan T.", role: "Options trader, Delhi", initials: "KT" },
            ].map((t, i) => (
              <FadeIn key={i} delay={i * 60}>
                <div className="flex flex-col h-full">
                  <p className="text-sm text-[var(--text-muted)] leading-relaxed mb-5 flex-1">"{t.quote}"</p>
                  <div className="flex items-center gap-3 pt-4 border-t border-[var(--border)]/50">
                    <div className="w-8 h-8 rounded-full bg-accent/10 text-accent text-label font-bold flex items-center justify-center flex-shrink-0">{t.initials}</div>
                    <div>
                      <div className="text-label font-semibold">{t.name}</div>
                      <div className="text-label text-[var(--text-muted)]">{t.role}</div>
                    </div>
                  </div>
                </div>
              </FadeIn>
            ))}
          </div>
        </div>
      </section>

      {/* ── FAQ ── */}
      <section className="px-4 py-16 border-t border-[var(--border)] bg-[var(--surface)]/50">
        <div className="max-w-5xl mx-auto md:flex gap-16">
          <FadeIn>
            <div className="md:w-52 flex-shrink-0 mb-8 md:mb-0">
              <div className="text-label text-accent font-semibold uppercase tracking-widest mb-2">FAQ</div>
              <h2 className="text-2xl font-bold">Common questions</h2>
            </div>
          </FadeIn>
          <div className="flex-1 space-y-1">
            {[
              { q: 'Is this free?', a: 'Yes. The scanner, market dashboard, and Telegram alerts are free. Advanced features will be available on a paid plan.' },
              { q: 'Is ScanBreakout SEBI registered?', a: 'No. This is an educational tool for pattern detection. It is not investment advice and we are not a SEBI-registered advisor.' },
              { q: 'How accurate are the signals?', a: 'Every signal is backtested. We show the track record transparently — wins, losses, and average return per signal. No cherry-picking.' },
              { q: 'Which stocks does it scan?', a: 'All NSE-listed stocks — over 3,000 symbols including large caps, mid caps, and small caps.' },
              { q: 'When are alerts sent?', a: 'Every evening after market close, typically between 4–6 PM IST.' },
            ].map((f, i) => (
              <FadeIn key={i} delay={i * 30}>
                <button onClick={() => setOpenFaq(openFaq === i ? null : i)}
                  className="w-full border-b border-[var(--border)]/60 py-4 text-left hover:text-accent transition">
                  <div className="flex items-center justify-between">
                    <span className="text-sm font-semibold">{f.q}</span>
                    <span className="text-[var(--text-muted)] text-lg leading-none ml-2 flex-shrink-0">{openFaq === i ? '−' : '+'}</span>
                  </div>
                  {openFaq === i && <p className="text-label text-[var(--text-muted)] mt-2 pr-6">{f.a}</p>}
                </button>
              </FadeIn>
            ))}
          </div>
        </div>
      </section>

      {/* ── TELEGRAM CTA ── */}
      <section className="px-4 py-20 border-t border-[var(--border)]">
        <FadeIn>
          <div className="max-w-lg mx-auto text-center">
            <h2 className="text-3xl font-bold mb-3">Never Miss a Breakout</h2>
            <p className="text-[var(--text-muted)] mb-8">Breakout signals with chart images, every evening after market close.</p>
            <div className="flex flex-col sm:flex-row gap-3 justify-center mb-8">
              <a href="https://t.me/ScanToTrade" target="_blank" rel="noopener"
                className="inline-flex items-center justify-center gap-2 px-7 py-3.5 rounded-xl bg-[#2AABEE] text-white font-semibold hover:bg-[#2AABEE]/90 transition shadow-lg shadow-[#2AABEE]/20">
                <svg className="w-5 h-5" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm4.64 6.8c-.15 1.58-.8 5.42-1.13 7.19-.14.75-.42 1-.68 1.03-.58.05-1.02-.38-1.58-.75-.88-.58-1.38-.94-2.23-1.5-.99-.65-.35-1.01.22-1.59.15-.15 2.71-2.48 2.76-2.69a.2.2 0 00-.05-.18c-.06-.05-.14-.03-.21-.02-.09.02-1.49.95-4.22 2.79-.4.27-.76.41-1.08.4-.36-.01-1.04-.2-1.55-.37-.63-.2-1.12-.31-1.08-.66.02-.18.27-.36.74-.55 2.92-1.27 4.86-2.11 5.83-2.51 2.78-1.16 3.35-1.36 3.73-1.36.08 0 .27.02.39.12.1.08.13.19.14.27-.01.06.01.24 0 .38z"/></svg>
                Join @ScanToTrade
              </a>
              <Link href="/scan" className="inline-flex items-center justify-center px-7 py-3.5 rounded-xl border border-[var(--border)] font-semibold hover:border-accent/30 transition">
                Open Scanner
              </Link>
            </div>
            <form onSubmit={async (e) => {
              e.preventDefault()
              const form = e.target as HTMLFormElement
              const email = (form.elements.namedItem('email') as HTMLInputElement).value
              if (!email) return
              try {
                await supabase.from('subscribers').upsert({ email }, { onConflict: 'email' })
                form.reset()
                alert('Subscribed! You\'ll get the weekly digest.')
              } catch {}
            }} className="border-t border-[var(--border)] pt-6">
              <p className="text-sm text-[var(--text-muted)] mb-3">Or get the weekly digest by email</p>
              <div className="flex gap-2 max-w-sm mx-auto">
                <input name="email" type="email" required placeholder="your@email.com"
                  className="flex-1 px-3 py-2 rounded-lg bg-[var(--surface)] border border-[var(--border)] text-sm focus:outline-none focus:border-accent" />
                <button type="submit" className="px-4 py-2 rounded-lg bg-accent text-white text-sm font-semibold hover:bg-accent/90 transition">Subscribe</button>
              </div>
            </form>
          </div>
        </FadeIn>
      </section>

      <footer className="px-4 pt-12 pb-8 border-t border-[var(--border)] bg-[var(--surface)]/30">
        <div className="max-w-5xl mx-auto">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-8 mb-10">
            {/* Brand */}
            <div className="col-span-2 md:col-span-1">
              <a href="/" className="flex items-center gap-2 mb-3">
                <svg width="20" height="20" viewBox="0 0 120 120" fill="none">
                  <rect width="120" height="120" rx="26" fill="#0f172a"/>
                  <line x1="20" y1="75" x2="100" y2="75" stroke="#334155" strokeWidth="2.5"/>
                  <rect x="48" y="42" width="24" height="33" rx="3" fill="#22c55e"/>
                  <line x1="60" y1="42" x2="60" y2="20" stroke="#22c55e" strokeWidth="3" strokeLinecap="round"/>
                  <polyline points="52,28 60,20 68,28" stroke="#22c55e" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" fill="none"/>
                  <line x1="60" y1="75" x2="60" y2="88" stroke="#22c55e" strokeWidth="3" strokeLinecap="round"/>
                </svg>
                <span className="text-sm font-bold">ScanBreakout</span>
              </a>
              <p className="text-label text-[var(--text-muted)] leading-relaxed">Automated breakout scanner for NSE stocks. Free daily alerts on Telegram.</p>
            </div>
            {/* Product */}
            <div>
              <div className="text-label font-semibold mb-3">Product</div>
              <div className="space-y-2">
                {[['Scanner', '/scan'], ['Market', '/market'], ['Results', '/results'], ['Track Record', '/track-record']].map(([l, h]) => (
                  <div key={l}><Link href={h} className="text-label text-[var(--text-muted)] hover:text-[var(--text)] transition">{l}</Link></div>
                ))}
              </div>
            </div>
            {/* Community */}
            <div>
              <div className="text-label font-semibold mb-3">Community</div>
              <div className="space-y-2">
                <div><a href="https://t.me/ScanToTrade" target="_blank" rel="noopener" className="text-label text-[var(--text-muted)] hover:text-[var(--text)] transition">Telegram Alerts</a></div>
                <div><a href="https://t.me/ScanTradeBot" target="_blank" rel="noopener" className="text-label text-[var(--text-muted)] hover:text-[var(--text)] transition">Feedback Bot</a></div>
              </div>
            </div>
            <div>
              <div className="text-label font-semibold mb-3">Legal</div>
              <div className="space-y-2">
                <div><a href="/privacy" className="text-label text-[var(--text-muted)] hover:text-[var(--text)] transition">Privacy Policy</a></div>
                <div><a href="/terms" className="text-label text-[var(--text-muted)] hover:text-[var(--text)] transition">Terms of Service</a></div>
                <p className="text-label text-[var(--text-muted)] leading-relaxed mt-2">Not SEBI registered. For educational purposes only. Not investment advice.</p>
              </div>
            </div>
          </div>
          <div className="pt-6 border-t border-[var(--border)] flex flex-col sm:flex-row items-center justify-between gap-2 text-label text-[var(--text-muted)]">
            <span>© {2026} ScanBreakout. Built for Indian traders.</span>
            <span>NSE data · Daily scans · Free to start</span>
          </div>
        </div>
      </footer>
    </div>
  )
}
