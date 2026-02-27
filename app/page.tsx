'use client'

import { useState, useEffect } from 'react'
import Link from 'next/link'
import { fetchCDN } from './lib/cdn'
import FadeIn from './components/FadeIn'
import CountUp from './components/CountUp'

interface TrackRecord {
  summary: { total_signals: number; wins: number; losses: number; win_rate: number; avg_return: number; closed: number; open: number; avg_win: number; avg_loss: number }
  by_pattern: Record<string, { total: number; win_rate: number; avg_return: number }>
}
interface Breadth { above_50_pct: number; above_200_pct: number; new_52w_highs: number; new_52w_lows: number; hl_ratio: number }

function regimeLabel(b: Breadth): { text: string; color: string; bg: string } {
  const hl = b.hl_ratio ?? 0, p50 = b.above_50_pct
  if (hl >= 2 && p50 >= 55) return { text: 'STRONG', color: 'text-bull', bg: 'bg-bull/10' }
  if (hl >= 1 && p50 >= 45) return { text: 'HEALTHY', color: 'text-bull/80', bg: 'bg-bull/10' }
  if (p50 >= 35) return { text: 'MIXED', color: 'text-yellow-400', bg: 'bg-yellow-400/10' }
  return { text: 'WEAK', color: 'text-bear', bg: 'bg-bear/10' }
}

export default function Landing() {
  const [track, setTrack] = useState<TrackRecord | null>(null)
  const [breadth, setBreadth] = useState<Breadth | null>(null)
  const [signalCount, setSignalCount] = useState(0)
  const [breakoutCount, setBreakoutCount] = useState(0)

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
      setBreakoutCount(signals?.filter((s: any) => s.drawing?.status === 'BREAKOUT' || s.drawing?.status === '52W_BREAKOUT').length || 0)
    })
  }, [])

  const regime = breadth ? regimeLabel(breadth) : null
  const topPatterns = track ? Object.entries(track.by_pattern)
    .filter(([, v]) => v.total >= 5)
    .sort((a, b) => b[1].win_rate - a[1].win_rate)
    .slice(0, 4) : []

  return (
    <div className="overflow-y-auto">
      {/* ── HERO ── */}
      <section className="relative px-4 pt-14 pb-16 md:pt-20 md:pb-24 text-center overflow-hidden">
        <div className="absolute inset-0 bg-gradient-to-b from-accent/[0.03] via-transparent to-transparent pointer-events-none" />

        <div className="relative max-w-3xl mx-auto">
          {/* Live badge */}
          {regime && (
            <div className="animate-slide-up stagger-1 inline-flex items-center gap-2 px-3 py-1.5 rounded-full border border-[var(--border)] bg-[var(--surface)] mb-5 text-label">
              <span className="relative flex h-2 w-2"><span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-bull opacity-75" /><span className="relative inline-flex rounded-full h-2 w-2 bg-bull" /></span>
              <span className="text-[var(--text-muted)]">Market:</span>
              <span className={`font-bold ${regime.color}`}>{regime.text}</span>
              {breakoutCount > 0 && <><span className="text-[var(--text-muted)]">·</span><span className="text-accent font-bold">{breakoutCount} breakouts today</span></>}
            </div>
          )}

          <h1 className="animate-slide-up stagger-2 text-3xl md:text-5xl font-bold tracking-tight mb-4 leading-[1.15]">
            Stop Scanning Charts Manually.{' '}
            <span className="bg-gradient-to-r from-bull via-accent to-bull bg-clip-text text-transparent animate-gradient">
              Let AI Find Breakouts.
            </span>
          </h1>

          <p className="animate-slide-up stagger-3 text-body md:text-title text-[var(--text-muted)] max-w-2xl mx-auto mb-8 leading-relaxed">
            Scans 3,000+ NSE stocks every evening for chart patterns, EMA surfer setups, and 52-week breakouts.
            Get signals with entry, stop loss, and target — delivered to Telegram.
          </p>

          <div className="animate-slide-up stagger-4 flex flex-col sm:flex-row items-center justify-center gap-3 mb-10">
            <Link href="/scan"
              className="px-7 py-3.5 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition shadow-lg shadow-accent/25 text-body">
              Open Scanner — Free
            </Link>
            <a href="https://t.me/ScanToTrade" target="_blank" rel="noopener"
              className="px-7 py-3.5 rounded-xl border border-[var(--border)] bg-[var(--surface)] font-semibold hover:border-accent/30 transition text-body flex items-center gap-2">
              <svg className="w-4 h-4" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm4.64 6.8c-.15 1.58-.8 5.42-1.13 7.19-.14.75-.42 1-.68 1.03-.58.05-1.02-.38-1.58-.75-.88-.58-1.38-.94-2.23-1.5-.99-.65-.35-1.01.22-1.59.15-.15 2.71-2.48 2.76-2.69a.2.2 0 00-.05-.18c-.06-.05-.14-.03-.21-.02-.09.02-1.49.95-4.22 2.79-.4.27-.76.41-1.08.4-.36-.01-1.04-.2-1.55-.37-.63-.2-1.12-.31-1.08-.66.02-.18.27-.36.74-.55 2.92-1.27 4.86-2.11 5.83-2.51 2.78-1.16 3.35-1.36 3.73-1.36.08 0 .27.02.39.12.1.08.13.19.14.27-.01.06.01.24 0 .38z"/></svg>
              Join Telegram Channel
            </a>
          </div>

          {/* Stats row */}
          <div className="animate-slide-up stagger-5 grid grid-cols-2 sm:grid-cols-4 gap-3 max-w-xl mx-auto">
            {[
              { value: signalCount || 120, suffix: '+', label: 'Active Signals', color: 'text-accent' },
              { value: 3000, suffix: '+', label: 'Stocks Scanned', color: '' },
              { value: track?.summary.win_rate || 0, suffix: '%', label: 'Win Rate', color: (track?.summary.win_rate || 0) >= 50 ? 'text-bull' : '' },
              { value: track?.summary.closed || 0, suffix: '', label: 'Signals Tracked', color: '' },
            ].map((s, i) => (
              <div key={i} className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
                <div className={`text-xl md:text-2xl font-bold font-mono tabular-nums ${s.color}`}>
                  <CountUp to={s.value} suffix={s.suffix} />
                </div>
                <div className="text-label text-[var(--text-muted)]">{s.label}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── HOW IT WORKS ── */}
      <section className="px-4 py-14 border-t border-[var(--border)]">
        <div className="max-w-4xl mx-auto">
          <FadeIn><h2 className="text-xl md:text-2xl font-bold text-center mb-10">How It Works</h2></FadeIn>
          <div className="grid md:grid-cols-3 gap-6">
            {[
              { step: '1', icon: '📡', title: 'Daily Scan', desc: 'Every evening after market close, our scanner analyzes 3,000+ NSE stocks for chart patterns, momentum setups, and breakouts.' },
              { step: '2', icon: '🎯', title: 'Actionable Signals', desc: 'Each signal comes with exact entry price, stop loss, target, and risk-reward ratio. No vague "stock looks good" — concrete levels.' },
              { step: '3', icon: '📱', title: 'Instant Alerts', desc: 'Breakout signals with chart images delivered to Telegram. Signal of the Day highlights the best setup.' },
            ].map((item, i) => (
              <FadeIn key={i} delay={i * 80}>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 h-full">
                  <div className="text-2xl mb-3 animate-float" style={{ animationDelay: `${i * 0.4}s` }}>{item.icon}</div>
                  <div className="text-body font-bold mb-2">{item.title}</div>
                  <div className="text-label text-[var(--text-muted)] leading-relaxed">{item.desc}</div>
                </div>
              </FadeIn>
            ))}
          </div>
        </div>
      </section>

      {/* ── FEATURES GRID ── */}
      <section className="px-4 py-14 border-t border-[var(--border)]">
        <div className="max-w-4xl mx-auto">
          <FadeIn><h2 className="text-xl md:text-2xl font-bold text-center mb-3">Everything You Need</h2></FadeIn>
          <FadeIn delay={50}><p className="text-body text-[var(--text-muted)] text-center mb-10 max-w-lg mx-auto">Most scanners just show you a list. We give you the full picture — patterns, fundamentals, market context, and earnings intelligence.</p></FadeIn>

          <div className="grid sm:grid-cols-2 gap-3">
            {[
              { icon: '📊', title: 'Pattern Detection', desc: 'Cup & Handle, Bull/Bear Flags, 52W Breakouts, Trendline Breaks, Head & Shoulders, Double Top/Bottom', tag: 'Core' },
              { icon: '🏄', title: 'EMA Surfer', desc: 'Finds stocks riding their moving averages. Detects bounces off 21/50/63 EMA with historical bounce success rate.', tag: 'Unique' },
              { icon: '📋', title: 'Results Calendar', desc: 'Upcoming earnings with AI-analyzed concall guidance, management tone, and historical result-day price reactions.', tag: 'Unique' },
              { icon: '🌡️', title: 'Market Breadth', desc: 'Real-time regime detection (Strong/Weak), % above key SMAs, 52W highs vs lows, advance/decline ratio.', tag: '' },
              { icon: '💪', title: 'Relative Strength', desc: 'Stocks outperforming Nifty 50 across 1W to 1Y periods. Per-sector rankings to find sector leaders.', tag: '' },
              { icon: '📈', title: 'Interactive Charts', desc: 'TradingView charts with pattern overlays, breakout lines, entry/SL/target levels drawn automatically.', tag: '' },
              { icon: '🧮', title: 'Fundamentals', desc: 'PE, market cap, sales & profit growth, OPM, ROE, F-Score — all in one view alongside technicals.', tag: '' },
              { icon: '🔔', title: 'Confidence Scoring', desc: 'Multi-factor scoring: volume profile, Minervini trend template, RSI, delivery %, pattern quality.', tag: '' },
            ].map((f, i) => (
              <FadeIn key={i} delay={i * 40}>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 hover:border-accent/20 transition card-glow h-full">
                  <div className="flex items-start gap-3">
                    <span className="text-xl flex-shrink-0">{f.icon}</span>
                    <div>
                      <div className="flex items-center gap-2 mb-1">
                        <span className="text-body font-semibold">{f.title}</span>
                        {f.tag && <span className={`text-label px-1.5 py-0.5 rounded font-bold ${f.tag === 'Unique' ? 'bg-accent/15 text-accent' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'}`}>{f.tag}</span>}
                      </div>
                      <div className="text-label text-[var(--text-muted)] leading-relaxed">{f.desc}</div>
                    </div>
                  </div>
                </div>
              </FadeIn>
            ))}
          </div>
        </div>
      </section>

      {/* ── TRACK RECORD ── */}
      {track && track.summary.closed > 10 && (
        <section className="px-4 py-14 border-t border-[var(--border)]">
          <div className="max-w-3xl mx-auto">
            <FadeIn><h2 className="text-xl md:text-2xl font-bold text-center mb-2">Transparent Track Record</h2></FadeIn>
            <FadeIn delay={50}><p className="text-body text-[var(--text-muted)] text-center mb-8">Every signal is tracked from detection to outcome. No hiding losses.</p></FadeIn>

            <FadeIn delay={100}>
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 mb-4">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 text-center mb-4">
                  <div>
                    <div className="text-2xl font-bold font-mono"><CountUp to={track.summary.closed} /></div>
                    <div className="text-label text-[var(--text-muted)]">Closed</div>
                  </div>
                  <div>
                    <div className={`text-2xl font-bold font-mono ${track.summary.win_rate >= 50 ? 'text-bull' : ''}`}>
                      <CountUp to={track.summary.win_rate} suffix="%" />
                    </div>
                    <div className="text-label text-[var(--text-muted)]">Win Rate</div>
                  </div>
                  <div>
                    <div className="text-2xl font-bold font-mono text-bull"><CountUp to={track.summary.avg_win} suffix="%" decimals={1} /></div>
                    <div className="text-label text-[var(--text-muted)]">Avg Win</div>
                  </div>
                  <div>
                    <div className="text-2xl font-bold font-mono text-bear"><CountUp to={Math.abs(track.summary.avg_loss)} suffix="%" decimals={1} prefix="-" /></div>
                    <div className="text-label text-[var(--text-muted)]">Avg Loss</div>
                  </div>
                </div>
                <div className="h-3 bg-[var(--surface-light)] rounded-full overflow-hidden flex">
                  <div className="h-full bg-bull/70" style={{ width: `${track.summary.wins / track.summary.closed * 100}%` }} />
                  <div className="h-full bg-bear/70" style={{ width: `${track.summary.losses / track.summary.closed * 100}%` }} />
                </div>
              </div>
            </FadeIn>

            {topPatterns.length > 0 && (
              <FadeIn delay={200}>
                <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
                  {topPatterns.map(([name, stat]) => (
                    <div key={name} className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3 text-center">
                      <div className="text-body font-semibold truncate">{name}</div>
                      <div className={`text-title font-bold font-mono ${stat.win_rate >= 50 ? 'text-bull' : 'text-bear'}`}>{stat.win_rate}%</div>
                      <div className="text-label text-[var(--text-muted)]">{stat.total} signals</div>
                    </div>
                  ))}
                </div>
              </FadeIn>
            )}

            <FadeIn delay={250}>
              <div className="text-center">
                <Link href="/track-record" className="text-accent text-body hover:underline">View full track record →</Link>
              </div>
            </FadeIn>
          </div>
        </section>
      )}

      {/* ── RESULTS CALENDAR HIGHLIGHT ── */}
      <section className="px-4 py-14 border-t border-[var(--border)]">
        <div className="max-w-4xl mx-auto">
          <div className="rounded-2xl border border-accent/20 bg-gradient-to-br from-accent/[0.04] to-transparent p-6 md:p-8">
            <div className="md:flex items-center gap-8">
              <div className="flex-1 mb-6 md:mb-0">
                <FadeIn>
                  <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-accent/10 text-accent text-label font-bold mb-3">✨ Unique Feature</div>
                  <h3 className="text-lg md:text-xl font-bold mb-3">Earnings Intelligence</h3>
                  <p className="text-body text-[var(--text-muted)] leading-relaxed mb-4">
                    Know what to expect before results day. Our AI analyzes concall transcripts to extract management guidance, tone (confident/cautious/defensive), and tracks whether previous guidance was met.
                  </p>
                  <ul className="space-y-2 text-body text-[var(--text-muted)]">
                    <li className="flex items-center gap-2"><span className="text-bull">✓</span> Historical result-day price reactions</li>
                    <li className="flex items-center gap-2"><span className="text-bull">✓</span> AI-extracted forward guidance</li>
                    <li className="flex items-center gap-2"><span className="text-bull">✓</span> Management tone analysis</li>
                    <li className="flex items-center gap-2"><span className="text-bull">✓</span> Guidance vs actual tracking</li>
                  </ul>
                </FadeIn>
              </div>
              <FadeIn delay={100}>
                <Link href="/results" className="block rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 w-full md:w-[260px] hover:border-accent/30 transition">
                  <div className="text-label text-[var(--text-muted)] mb-2">Example</div>
                  <div className="flex items-center gap-2 mb-2">
                    <span className="text-body font-bold">INFY</span>
                    <span className="text-label px-1.5 py-0.5 rounded bg-bull/10 text-bull font-bold">confident</span>
                  </div>
                  <div className="space-y-1 text-label">
                    <div className="flex justify-between"><span className="text-[var(--text-muted)]">Avg move</span><span className="font-mono">±3.8%</span></div>
                    <div className="flex justify-between"><span className="text-[var(--text-muted)]">Bias</span><span className="text-bull font-bold">bullish (6/8)</span></div>
                    <div className="flex justify-between"><span className="text-[var(--text-muted)]">Guidance</span><span className="font-mono">Rev +5-7%</span></div>
                  </div>
                  <div className="mt-3 text-accent text-label font-medium">View results calendar →</div>
                </Link>
              </FadeIn>
            </div>
          </div>
        </div>
      </section>

      {/* ── MARKET PAGE HIGHLIGHT ── */}
      <section className="px-4 py-14 border-t border-[var(--border)]">
        <div className="max-w-4xl mx-auto md:flex items-center gap-10">
          <FadeIn>
            <div className="flex-1 mb-6 md:mb-0">
              <h3 className="text-lg md:text-xl font-bold mb-3">Know When to Trade</h3>
              <p className="text-body text-[var(--text-muted)] leading-relaxed mb-4">
                Breakouts work in strong markets and fail in weak ones. Our market breadth dashboard tells you the regime before you take a trade.
              </p>
              <div className="space-y-2 text-body text-[var(--text-muted)]">
                <div className="flex items-center gap-2"><span className="text-bull">✓</span> Market regime: Strong / Healthy / Mixed / Weak</div>
                <div className="flex items-center gap-2"><span className="text-bull">✓</span> Sector rotation — which sectors are leading</div>
                <div className="flex items-center gap-2"><span className="text-bull">✓</span> Relative strength rankings across timeframes</div>
              </div>
              <Link href="/market" className="inline-block mt-4 text-accent text-body hover:underline">Explore market dashboard →</Link>
            </div>
          </FadeIn>
          {breadth && (
            <FadeIn delay={100}>
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-5 w-full md:w-[260px]">
                <div className="flex items-center gap-2 mb-3">
                  <span className="text-label text-[var(--text-muted)]">Live Breadth</span>
                  {regime && <span className={`text-label font-bold ${regime.color} ${regime.bg} px-1.5 py-0.5 rounded`}>{regime.text}</span>}
                </div>
                {[
                  { label: '> 200 SMA', pct: breadth.above_200_pct },
                  { label: '> 50 SMA', pct: breadth.above_50_pct },
                ].map(g => (
                  <div key={g.label} className="mb-2">
                    <div className="flex justify-between text-label mb-0.5">
                      <span className="text-[var(--text-muted)]">{g.label}</span>
                      <span className="font-mono">{g.pct}%</span>
                    </div>
                    <div className="h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
                      <div className={`h-full rounded-full ${g.pct >= 55 ? 'bg-bull/70' : g.pct >= 40 ? 'bg-yellow-400/70' : 'bg-bear/70'}`} style={{ width: `${g.pct}%` }} />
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

      {/* ── TELEGRAM CTA ── */}
      <section className="px-4 py-16 border-t border-[var(--border)]">
        <FadeIn>
          <div className="max-w-md mx-auto text-center">
            <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-8 animate-pulse-glow">
              <div className="text-3xl mb-3">📢</div>
              <h2 className="text-xl font-bold mb-2">Free Daily Alerts</h2>
              <p className="text-body text-[var(--text-muted)] mb-2">
                Breakout signals with chart images, every evening after market close.
              </p>
              <p className="text-body text-[var(--text-muted)] mb-6">
                Plus: Signal of the Day ⭐ and weekly performance digest.
              </p>
              <a href="https://t.me/ScanToTrade" target="_blank" rel="noopener"
                className="inline-flex items-center gap-2 px-7 py-3.5 rounded-xl bg-[#2AABEE] text-white font-semibold hover:bg-[#2AABEE]/90 transition shadow-lg shadow-[#2AABEE]/20">
                <svg className="w-5 h-5" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm4.64 6.8c-.15 1.58-.8 5.42-1.13 7.19-.14.75-.42 1-.68 1.03-.58.05-1.02-.38-1.58-.75-.88-.58-1.38-.94-2.23-1.5-.99-.65-.35-1.01.22-1.59.15-.15 2.71-2.48 2.76-2.69a.2.2 0 00-.05-.18c-.06-.05-.14-.03-.21-.02-.09.02-1.49.95-4.22 2.79-.4.27-.76.41-1.08.4-.36-.01-1.04-.2-1.55-.37-.63-.2-1.12-.31-1.08-.66.02-.18.27-.36.74-.55 2.92-1.27 4.86-2.11 5.83-2.51 2.78-1.16 3.35-1.36 3.73-1.36.08 0 .27.02.39.12.1.08.13.19.14.27-.01.06.01.24 0 .38z"/></svg>
                Join @ScanToTrade
              </a>
              <div className="mt-4">
                <Link href="/scan" className="text-accent text-body hover:underline">or explore the scanner →</Link>
              </div>
            </div>
          </div>
        </FadeIn>
      </section>

      {/* ── FOOTER ── */}
      <footer className="px-4 py-6 text-center text-label text-[var(--text-muted)] border-t border-[var(--border)]">
        <p>Built for Indian traders · Scans NSE daily · Not financial advice</p>
      </footer>
    </div>
  )
}
