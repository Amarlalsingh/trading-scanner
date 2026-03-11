'use client'
/**
 * Investing page — merged Results + Portfolio + Investor Screener.
 *
 * Tabs:
 *   Updates   : Action feed — upcoming results, recent concall analyses, recommendation changes
 *   Portfolio : Holdings with checklist scores, guidance trajectory, concall history
 *   Ideas     : New stock candidates from investor screener
 */
import { useState, useEffect } from 'react'
import { fetchCDN } from '../lib/cdn'
import { supabase } from '../lib/supabase'
import Link from 'next/link'
import FadeIn from '../components/FadeIn'

// ── Types ────────────────────────────────────────────────────────────────────
interface Stock { symbol: string; name: string }
interface Portfolio { increase: Stock[]; new: Stock[]; hold: Stock[]; trim: Stock[]; eliminate: Stock[]; updated: string }
interface Fund { symbol: string; sales_growth_ttm?: number; profit_growth_ttm?: number; opm_latest?: number; opm_expanding?: boolean; roe_latest?: number; roe_improving?: boolean; sales_growth_3y?: number; profit_growth_3y?: number; pe_ratio?: number; market_cap?: number; fundamental_score?: number; sector?: string }
interface ConcallQuarter {
  quarter: string; tone: string; tone_reasoning?: string; key_quote?: string; transcript_url?: string
  guidance: { metric: string; target: string; timeframe: string }[]
  actuals: { metric: string; value: string; yoy_change: string }[]
  highlights: string[]; risks: string[]
  analyst_concerns?: string[]
  prev_guidance_met?: { metric: string; guided: string; actual: string; verdict: string }[]
}
interface ResultEntry { symbol: string; company: string; meeting_date: string }
interface Candidate { symbol: string; score: number; max_score: number; checklist: string; reasons: string[]; flags: string[]; sector?: string; pe?: number; peg?: number; guided_growth?: number; tone?: string; trajectory?: string; sales_growth?: number; profit_growth?: number }

const CATEGORIES = [
  { key: 'increase', label: '📈 Increase', color: 'text-bull', bg: 'bg-bull/10' },
  { key: 'new', label: '🆕 New', color: 'text-accent', bg: 'bg-accent/10' },
  { key: 'hold', label: '✋ Hold', color: 'text-[var(--text)]', bg: 'bg-[var(--surface-light)]' },
  { key: 'trim', label: '✂️ Trim', color: 'text-yellow-400', bg: 'bg-yellow-400/10' },
  { key: 'eliminate', label: '❌ Exit', color: 'text-bear', bg: 'bg-bear/10' },
] as const

type Tab = 'updates' | 'portfolio' | 'ideas'

function formatMcap(v: number) {
  const cr = v / 1e7
  return cr >= 100000 ? `₹${(cr/100000).toFixed(1)}L Cr` : `₹${Math.round(cr).toLocaleString('en-IN')} Cr`
}

function daysUntil(d: string): number {
  try { const dt = new Date(d); const now = new Date(); now.setHours(0,0,0,0); return Math.round((dt.getTime()-now.getTime())/86400000) } catch { return 999 }
}

function ToneBadge({ tone }: { tone: string }) {
  const cls = tone === 'confident' ? 'bg-bull/15 text-bull' : tone === 'cautious' ? 'bg-yellow-500/15 text-yellow-400' : tone === 'defensive' ? 'bg-bear/15 text-bear' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'
  return <span className={`px-1.5 py-0.5 rounded text-label font-bold ${cls}`}>{tone}</span>
}

// ── Guidance Trajectory (mini version for UI) ────────────────────────────────
function GuidanceTrajectory({ quarters }: { quarters: ConcallQuarter[] }) {
  if (quarters.length < 2) return null
  // Show guidance metric across quarters
  const guidanceByQ = quarters.map(q => {
    const g = q.guidance.find(g => /(revenue|sales|growth|aum|topline)/i.test(g.metric))
    return { quarter: q.quarter, target: g?.target, tone: q.tone }
  }).filter(g => g.target || g.tone)

  if (guidanceByQ.length < 2) return null

  return (
    <div className="flex items-center gap-1 flex-wrap">
      {guidanceByQ.slice(-4).map((g, i) => (
        <div key={i} className="flex items-center gap-1">
          {i > 0 && <span className="text-[var(--text-muted)]">→</span>}
          <span className="text-label">
            <span className="text-[var(--text-muted)]">{g.quarter.replace(/\s+FY\d+/, '')}</span>
            {g.target && <span className="font-mono text-accent ml-1">{g.target}</span>}
          </span>
        </div>
      ))}
    </div>
  )
}

// ── Main Page ────────────────────────────────────────────────────────────────
export default function InvestingPage() {
  const [tab, setTab] = useState<Tab>('updates')
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null)
  const [funds, setFunds] = useState<Map<string, Fund>>(new Map())
  const [concalls, setConcalls] = useState<Record<string, ConcallQuarter[]>>({})
  const [results, setResults] = useState<ResultEntry[]>([])
  const [candidates, setCandidates] = useState<Candidate[]>([])
  const [expanded, setExpanded] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const load = async () => {
      try {
        const [marketData, fundList, cc, cal] = await Promise.all([
          fetchCDN<{sector: string; data: any}[]>('api/market.json').catch(async () => {
            const r = await supabase.from('market_cache').select('sector, data').not('sector', 'like', '_sr_%')
            return (r.data || []) as any
          }),
          fetchCDN<Fund[]>('api/fundamentals.json').catch(() => []),
          fetchCDN<Record<string, ConcallQuarter[]>>('api/concall_guidance.json').catch(() => ({})),
          fetchCDN<ResultEntry[]>('api/results.json').catch(() => []),
        ])

        const fm = new Map<string, Fund>()
        for (const f of fundList) fm.set(f.symbol, f)
        setFunds(fm)
        setConcalls(cc)
        setResults(cal)

        if (marketData) {
          const pfRow = marketData.find((r: any) => r.sector === '_portfolio')
          if (pfRow) setPortfolio(pfRow.data as Portfolio)
          const invRow = marketData.find((r: any) => r.sector === '_investor_screen')
          if (invRow?.data?.candidates) setCandidates(invRow.data.candidates)
        }
      } catch (e) { console.error(e) }
      finally { setLoading(false) }
    }
    load()
  }, [])

  if (loading) return (
    <div className="flex items-center justify-center h-[80vh]">
      <div className="animate-pulse space-y-3 w-full max-w-sm px-8">
        {[1,2,3].map(i => <div key={i} className="h-16 bg-[var(--surface-light)] rounded-xl" />)}
      </div>
    </div>
  )

  const allPfSymbols = portfolio ? [...portfolio.increase, ...portfolio.new, ...portfolio.hold, ...portfolio.trim, ...portfolio.eliminate] : []
  const pfSymbolSet = new Set(allPfSymbols.map(s => s.symbol))

  // Upcoming results for portfolio/watchlist stocks
  const upcomingResults = results
    .filter(r => pfSymbolSet.has(r.symbol))
    .map(r => ({ ...r, days: daysUntil(r.meeting_date) }))
    .filter(r => r.days >= 0 && r.days <= 30)
    .sort((a, b) => a.days - b.days)

  // Recent concall updates (stocks with concall data, sorted by recency)
  const recentConcalls = Object.entries(concalls)
    .filter(([sym]) => pfSymbolSet.has(sym))
    .filter(([, qs]) => qs.length > 0)
    .sort((a, b) => (b[1][0]?.quarter || '').localeCompare(a[1][0]?.quarter || ''))

  // ── UPDATES TAB ────────────────────────────────────────────────────────
  const updatesTab = (
    <div className="space-y-6">
      {/* Upcoming results */}
      {upcomingResults.length > 0 && (
        <div>
          <div className="text-label text-[var(--text-muted)] uppercase mb-2">📅 Upcoming Results</div>
          <div className="space-y-1">
            {upcomingResults.map(r => {
              const daysColor = r.days <= 1 ? 'text-bear font-bold' : r.days <= 3 ? 'text-yellow-400' : 'text-[var(--text-muted)]'
              const daysText = r.days === 0 ? 'Today' : r.days === 1 ? 'Tomorrow' : `${r.days}d`
              return (
                <Link key={r.symbol} href={`/scan?symbol=${r.symbol}`}
                  className="flex items-center gap-3 px-3 py-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] hover:border-accent/20 transition">
                  <span className="font-semibold text-body min-w-[80px]">{r.symbol}</span>
                  <span className="text-label text-[var(--text-muted)] truncate flex-1">{r.company}</span>
                  <span className={`text-label font-mono ${daysColor}`}>{daysText}</span>
                </Link>
              )
            })}
          </div>
        </div>
      )}

      {/* Recent concall analyses */}
      <div>
        <div className="text-label text-[var(--text-muted)] uppercase mb-2">📊 Recent Concall Analysis</div>
        {recentConcalls.length === 0 ? (
          <div className="text-body text-[var(--text-muted)] py-4">No concall data yet. Data builds up automatically every 6 hours.</div>
        ) : (
          <div className="space-y-2">
            {recentConcalls.slice(0, 10).map(([sym, qs]) => {
              const latest = qs[0]
              const f = funds.get(sym)
              const isExp = expanded === `update_${sym}`
              return (
                <FadeIn key={sym}>
                  <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] overflow-hidden">
                    <div onClick={() => setExpanded(isExp ? null : `update_${sym}`)}
                      className="flex items-center gap-3 px-3 py-2.5 cursor-pointer hover:bg-[var(--surface-light)]/50 transition">
                      <Link href={`/scan?symbol=${sym}`} onClick={e => e.stopPropagation()}
                        className="font-semibold text-body text-accent hover:underline min-w-[80px]">{sym}</Link>
                      <ToneBadge tone={latest.tone} />
                      <span className="text-label text-[var(--text-muted)]">{latest.quarter}</span>
                      <div className="flex-1" />
                      <GuidanceTrajectory quarters={qs} />
                      <span className={`text-[var(--text-muted)] text-body transition ${isExp ? 'rotate-180' : ''}`}>▾</span>
                    </div>
                    {isExp && (
                      <div className="px-3 py-3 border-t border-[var(--border)] space-y-3">
                        {latest.key_quote && (
                          <div className="text-body italic text-[var(--text-muted)] border-l-2 border-accent/30 pl-2">"{latest.key_quote}"</div>
                        )}
                        {latest.guidance.length > 0 && (
                          <div>
                            <div className="text-label text-[var(--text-muted)] mb-1">Guidance</div>
                            {latest.guidance.map((g, i) => (
                              <div key={i} className="text-body">{g.metric}: <span className="font-mono text-accent">{g.target}</span> <span className="text-[var(--text-muted)]">({g.timeframe})</span></div>
                            ))}
                          </div>
                        )}
                        {latest.prev_guidance_met && latest.prev_guidance_met.length > 0 && (
                          <div>
                            <div className="text-label text-[var(--text-muted)] mb-1">Guidance Track Record</div>
                            {latest.prev_guidance_met.map((g, i) => (
                              <div key={i} className="text-body flex items-center gap-2">
                                <span>{g.metric}: guided {g.guided} → actual {g.actual}</span>
                                <span className={`text-label font-bold ${g.verdict === 'beat' ? 'text-bull' : g.verdict === 'missed' ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{g.verdict}</span>
                              </div>
                            ))}
                          </div>
                        )}
                        {latest.highlights.length > 0 && (
                          <div>
                            <div className="text-label text-[var(--text-muted)] mb-1">Highlights</div>
                            {latest.highlights.map((h, i) => <div key={i} className="text-body text-[var(--text-muted)]">• {h}</div>)}
                          </div>
                        )}
                        {latest.risks.length > 0 && (
                          <div>
                            <div className="text-label text-[var(--text-muted)] mb-1">Risks</div>
                            {latest.risks.map((r, i) => <div key={i} className="text-body text-bear/80">• {r}</div>)}
                          </div>
                        )}
                        {/* Quarter-over-quarter tone */}
                        {qs.length >= 2 && (
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="text-label text-[var(--text-muted)]">Tone history:</span>
                            {qs.slice(0, 5).reverse().map((q, i) => (
                              <span key={i} className="text-label"><ToneBadge tone={q.tone} /></span>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </FadeIn>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )

  // ── PORTFOLIO TAB ──────────────────────────────────────────────────────
  const portfolioTab = !portfolio ? (
    <div className="text-center py-12 text-[var(--text-muted)]">No portfolio data</div>
  ) : (
    <div className="space-y-4">
      <div className="text-label text-[var(--text-muted)]">{allPfSymbols.length} stocks · Updated {portfolio.updated}</div>
      {CATEGORIES.map(cat => {
        const stocks = portfolio[cat.key as keyof Portfolio] as Stock[]
        if (!stocks?.length) return null
        return (
          <div key={cat.key}>
            <div className={`flex items-center gap-2 px-3 py-1.5 rounded-t-lg ${cat.bg}`}>
              <span className={`font-semibold text-body ${cat.color}`}>{cat.label}</span>
              <span className="text-label text-[var(--text-muted)]">{stocks.length}</span>
            </div>
            <div className="border border-[var(--border)] border-t-0 rounded-b-lg divide-y divide-[var(--border)]">
              {stocks.map(s => {
                const f = funds.get(s.symbol)
                const cc = concalls[s.symbol]
                const isExp = expanded === `pf_${s.symbol}`
                const latestTone = cc?.[0]?.tone
                return (
                  <div key={s.symbol}>
                    <div onClick={() => setExpanded(isExp ? null : `pf_${s.symbol}`)}
                      className="flex items-center gap-2 px-3 py-2 cursor-pointer hover:bg-[var(--surface-light)]/50 transition">
                      <Link href={`/scan?symbol=${s.symbol}`} onClick={e => e.stopPropagation()}
                        className="font-semibold text-body text-accent hover:underline min-w-[80px]">{s.symbol}</Link>
                      {latestTone && <ToneBadge tone={latestTone} />}
                      <span className="text-label text-[var(--text-muted)] truncate hidden sm:block flex-1">{s.name}</span>
                      <div className="flex items-center gap-2 ml-auto flex-shrink-0">
                        {f?.sales_growth_ttm != null && <span className={`font-mono text-label ${f.sales_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>S{f.sales_growth_ttm > 0 ? '+' : ''}{f.sales_growth_ttm}%</span>}
                        {f?.profit_growth_ttm != null && <span className={`font-mono text-label ${f.profit_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>P{f.profit_growth_ttm > 0 ? '+' : ''}{f.profit_growth_ttm}%</span>}
                        {f?.pe_ratio != null && <span className="font-mono text-label text-[var(--text-muted)]">PE {f.pe_ratio}</span>}
                        <span className={`text-[var(--text-muted)] text-body transition ${isExp ? 'rotate-180' : ''}`}>▾</span>
                      </div>
                    </div>
                    {isExp && (
                      <div className="px-3 py-3 bg-[var(--surface-light)]/30 space-y-3">
                        {/* Fundamentals */}
                        {f && (
                          <div className="grid grid-cols-3 sm:grid-cols-5 gap-x-4 gap-y-1.5 text-body">
                            {f.market_cap != null && <div><span className="text-[var(--text-muted)] text-label">MCap</span><br/><span className="font-mono">{formatMcap(f.market_cap)}</span></div>}
                            {f.pe_ratio != null && <div><span className="text-[var(--text-muted)] text-label">PE</span><br/><span className="font-mono">{f.pe_ratio}</span></div>}
                            {f.opm_latest != null && <div><span className="text-[var(--text-muted)] text-label">OPM</span><br/><span className="font-mono">{f.opm_latest}%{f.opm_expanding ? ' ↑' : ''}</span></div>}
                            {f.roe_latest != null && <div><span className="text-[var(--text-muted)] text-label">RoE</span><br/><span className="font-mono">{f.roe_latest}%</span></div>}
                            {f.sector && <div><span className="text-[var(--text-muted)] text-label">Sector</span><br/>{f.sector}</div>}
                          </div>
                        )}
                        {/* Guidance trajectory */}
                        {cc && cc.length >= 2 && (
                          <div>
                            <div className="text-label text-[var(--text-muted)] mb-1">Guidance Trajectory</div>
                            <GuidanceTrajectory quarters={cc} />
                          </div>
                        )}
                        {/* Latest concall */}
                        {cc && cc[0] && (
                          <div>
                            <div className="text-label text-[var(--text-muted)] mb-1">Latest: {cc[0].quarter} <ToneBadge tone={cc[0].tone} /></div>
                            {cc[0].key_quote && <div className="text-body italic text-[var(--text-muted)] border-l-2 border-accent/30 pl-2 mb-2">"{cc[0].key_quote}"</div>}
                            {cc[0].guidance.map((g, i) => (
                              <div key={i} className="text-body">{g.metric}: <span className="font-mono text-accent">{g.target}</span></div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          </div>
        )
      })}
    </div>
  )

  // ── IDEAS TAB ──────────────────────────────────────────────────────────
  const ideasTab = (
    <div className="space-y-4">
      <div className="text-label text-[var(--text-muted)]">
        Stocks matching the investor checklist — scored on future growth visibility, market share gains, operating leverage, and forward PEG.
      </div>
      {candidates.length === 0 ? (
        <div className="text-center py-12 text-[var(--text-muted)]">
          <p className="text-title mb-2">Building data...</p>
          <p className="text-body opacity-60">Concall analysis runs every 6 hours. Ideas appear as more stocks are analyzed.</p>
        </div>
      ) : (
        <div className="space-y-2">
          {candidates.map((c, i) => {
            const isExp = expanded === `idea_${c.symbol}`
            return (
              <FadeIn key={c.symbol} delay={i * 30}>
                <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] overflow-hidden">
                  <div onClick={() => setExpanded(isExp ? null : `idea_${c.symbol}`)}
                    className="flex items-center gap-3 px-3 py-2.5 cursor-pointer hover:bg-[var(--surface-light)]/50 transition">
                    <span className="text-label font-mono text-[var(--text-muted)] w-5">{i + 1}</span>
                    <Link href={`/scan?symbol=${c.symbol}`} onClick={e => e.stopPropagation()}
                      className="font-semibold text-body text-accent hover:underline min-w-[80px]">{c.symbol}</Link>
                    <span className="text-label">{c.checklist}</span>
                    <span className="text-label text-[var(--text-muted)]">{c.score}/{c.max_score}</span>
                    <div className="flex-1" />
                    {c.tone && <ToneBadge tone={c.tone} />}
                    {c.guided_growth && <span className="font-mono text-label text-accent">↑{c.guided_growth}%</span>}
                    {c.peg && <span className="font-mono text-label text-[var(--text-muted)]">PEG {c.peg}</span>}
                    {c.trajectory && <span className={`text-label ${c.trajectory === 'upgrading' ? 'text-bull' : c.trajectory === 'downgrading' ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{c.trajectory === 'upgrading' ? '📈' : c.trajectory === 'downgrading' ? '📉' : '➡️'}</span>}
                    <span className={`text-[var(--text-muted)] text-body transition ${isExp ? 'rotate-180' : ''}`}>▾</span>
                  </div>
                  {isExp && (
                    <div className="px-3 py-3 border-t border-[var(--border)] space-y-2">
                      <div className="text-label text-[var(--text-muted)]">{c.sector} · PE {c.pe || '?'}</div>
                      {c.reasons.length > 0 && (
                        <div className="space-y-0.5">
                          {c.reasons.map((r, j) => <div key={j} className="text-body text-bull/80">✓ {r}</div>)}
                        </div>
                      )}
                      {c.flags && c.flags.length > 0 && (
                        <div className="space-y-0.5">
                          {c.flags.map((f, j) => <div key={j} className="text-body text-bear/80">{f}</div>)}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </FadeIn>
            )
          })}
        </div>
      )}
    </div>
  )

  return (
    <div className="max-w-3xl mx-auto px-4 py-4">
      {/* Tab bar */}
      <div className="flex items-center gap-1 mb-4 bg-[var(--surface)] rounded-xl p-1 border border-[var(--border)]">
        {([
          { key: 'updates' as Tab, label: 'Updates', count: upcomingResults.length + recentConcalls.length },
          { key: 'portfolio' as Tab, label: 'Portfolio', count: allPfSymbols.length },
          { key: 'ideas' as Tab, label: '🎯 Ideas', count: candidates.length },
        ]).map(t => (
          <button key={t.key} onClick={() => setTab(t.key)}
            className={`flex-1 px-3 py-2 rounded-lg text-body font-medium transition ${
              tab === t.key ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'text-[var(--text-muted)] hover:text-[var(--text)]'
            }`}>
            {t.label} {t.count > 0 && <span className="text-label opacity-60 ml-1">{t.count}</span>}
          </button>
        ))}
      </div>

      {tab === 'updates' && updatesTab}
      {tab === 'portfolio' && portfolioTab}
      {tab === 'ideas' && ideasTab}
    </div>
  )
}
