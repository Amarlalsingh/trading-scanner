'use client'
/**
 * Investing page — merged Results + Portfolio + Investor Screener.
 * 
 * North star: When a concall happens → show what changed → recommend action.
 * Every stock card answers: "What changed and what should I do?"
 */
import { useState, useEffect } from 'react'
import { fetchCDN } from '../lib/cdn'
import { supabase } from '../lib/supabase'
import Link from 'next/link'
import FadeIn from '../components/FadeIn'

interface Stock { symbol: string; name: string }
interface Portfolio { increase: Stock[]; new: Stock[]; hold: Stock[]; trim: Stock[]; eliminate: Stock[]; updated: string }
interface Fund { symbol: string; sales_growth_ttm?: number; profit_growth_ttm?: number; opm_latest?: number; opm_expanding?: boolean; roe_latest?: number; roe_improving?: boolean; sales_growth_3y?: number; profit_growth_3y?: number; pe_ratio?: number; market_cap?: number; sector?: string }
interface CQ {
  quarter: string; tone: string; tone_reasoning?: string; key_quote?: string; transcript_url?: string
  guidance: { metric: string; target: string; timeframe: string }[]
  actuals: { metric: string; value: string; yoy_change: string }[]
  highlights: string[]; risks: string[]
  analyst_concerns?: string[]
  prev_guidance_met?: { metric: string; guided: string; actual: string; verdict: string }[]
}
interface ResultEntry { symbol: string; company: string; meeting_date: string }
interface Candidate { symbol: string; score: number; max_score: number; checklist: string; reasons: string[]; flags: string[]; sector?: string; pe?: number; peg?: number; guided_growth?: number; tone?: string; trajectory?: string }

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

// ── Analyze what changed between quarters ────────────────────────────────────
function analyzeChanges(quarters: CQ[]): { summary: string; sentiment: 'positive' | 'negative' | 'neutral'; action?: string } {
  if (!quarters.length) return { summary: '', sentiment: 'neutral' }
  const latest = quarters[0]
  let positives = 0, negatives = 0
  const parts: string[] = []

  const getGrowthNum = (q: CQ) => {
    const g = q.guidance.find(g => /(revenue|sales|growth|aum|topline)/i.test(g.metric))
    if (!g) return null
    const t = g.target.toLowerCase()
    if (t.includes('double') && t.includes('digit')) return { val: 15, text: g.target, tf: g.timeframe }
    const nums = g.target.match(/[\d.]+/g)?.map(Number).filter(n => n < 200)
    return nums?.length ? { val: nums.reduce((a, b) => a + b, 0) / nums.length, text: g.target, tf: g.timeframe } : null
  }

  // Best revenue actual
  const revActual = latest.actuals.find(a => /(revenue|total income|net sales)/i.test(a.metric))
  const revYoy = revActual?.yoy_change?.match(/[+-]?\d+/)?.[0]
  const revGrowth = revYoy ? parseInt(revYoy) : null

  const latestG = getGrowthNum(latest)

  if (quarters.length >= 2) {
    const prev = quarters[1]
    const prevG = getGrowthNum(prev)

    // Guidance trajectory
    if (latestG && prevG) {
      const delta = latestG.val - prevG.val
      if (delta > 3) { parts.push(`📈 Guidance raised to ${latestG.text}`); positives += 2 }
      else if (delta < -3) { parts.push(`📉 Guidance cut to ${latestG.text} (was ${prevG.text})`); negatives += 2 }
      else parts.push(`Guidance steady ${latestG.text}`)
    } else if (prevG && !latestG) {
      parts.push(`⚠️ Guidance withdrawn (was ${prevG.text})`); negatives += 2
    } else if (latestG && !prevG) {
      // Compare guidance vs actual — if guiding lower than current growth, it's a slowdown signal
      if (revGrowth && latestG.val < revGrowth * 0.8) {
        parts.push(`⚠️ Guides ${latestG.text} but growing ${revGrowth}% — slowdown ahead?`); negatives++
      } else {
        parts.push(`Guides ${latestG.text} for ${latestG.tf || 'next year'}`); positives++
      }
    }

    // Tone shift
    const toneRank: Record<string, number> = { confident: 3, neutral: 2, cautious: 1, defensive: 0 }
    const tDelta = (toneRank[latest.tone] ?? 2) - (toneRank[prev.tone] ?? 2)
    if (tDelta > 0) { parts.push(`Tone: ${prev.tone} → ${latest.tone}`); positives++ }
    if (tDelta < -1) { parts.push(`Tone: ${prev.tone} → ${latest.tone}`); negatives++ }
  } else {
    // Single quarter
    if (latestG) {
      if (revGrowth && latestG.val < revGrowth * 0.8) {
        parts.push(`⚠️ Guides ${latestG.text} but growing ${revGrowth}%`); negatives++
      } else {
        parts.push(`Guides ${latestG.text}`)
      }
    }
  }

  // Revenue growth as one compact number
  if (revGrowth) {
    if (revGrowth >= 20) { parts.push(`Revenue ${revGrowth > 0 ? '+' : ''}${revGrowth}%`); positives++ }
    else if (revGrowth < 0) { parts.push(`Revenue ${revGrowth}%`); negatives++ }
  }

  // Guidance track record
  if (latest.prev_guidance_met?.length) {
    const beats = latest.prev_guidance_met.filter(g => g.verdict === 'beat').length
    const misses = latest.prev_guidance_met.filter(g => g.verdict === 'missed').length
    if (beats > misses) { parts.push(`Beat ${beats} targets`); positives++ }
    if (misses > beats) { parts.push(`Missed ${misses} targets`); negatives++ }
  }

  const sentiment = positives > negatives ? 'positive' : negatives > positives ? 'negative' : 'neutral'
  let action: string | undefined
  if (sentiment === 'positive' && positives >= 2) action = '🟢 Increase'
  else if (sentiment === 'negative' && negatives >= 2) action = '🔴 Trim'
  else if (sentiment === 'negative') action = '🟡 Watch'

  return { summary: parts.join(' · '), sentiment, action }
}

function ToneBadge({ tone }: { tone: string }) {
  const cls = tone === 'confident' ? 'bg-bull/15 text-bull' : tone === 'cautious' ? 'bg-yellow-500/15 text-yellow-400' : tone === 'defensive' ? 'bg-bear/15 text-bear' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'
  return <span className={`px-1.5 py-0.5 rounded text-label font-bold ${cls}`}>{tone}</span>
}


// Normalize metric names for consistency across stocks
function normalizeMetric(name: string): string {
  const n = name.toLowerCase().trim()
  if (/^(total )?revenue|net sales|total income|revenue from operations/.test(n)) return 'Revenue'
  if (/ebitda margin|operating margin|stand-?alone ebitda margin/.test(n)) return 'EBITDA Margin'
  if (/^ebitda|operating profit/.test(n)) return 'EBITDA'
  if (/^pat |net profit|profit after tax/.test(n)) return 'PAT'
  if (/pat margin|net margin/.test(n)) return 'PAT Margin'
  if (/total gross income/.test(n)) return 'Revenue'
  if (/total net income/.test(n)) return 'Net Revenue'
  return name
}

function cleanYoY(v: string | undefined): string | null {
  if (!v || v === 'N/A' || v === 'None' || v === 'stable' || v === '' || v === 'null') return null
  return v
}

function cleanValue(v: string | undefined): string | null {
  if (!v || v === 'N/A' || v === 'None' || v === '' || v === 'null') return null
  return v
}

// ── Concall Story Card ───────────────────────────────────────────────────────
function ConcallCard({ symbol, quarters, fund, defaultOpen }: { symbol: string; quarters: CQ[]; fund?: Fund; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen || false)
  const latest = quarters[0]
  if (!latest) return null
  const { summary, sentiment, action } = analyzeChanges(quarters)
  const borderColor = sentiment === 'positive' ? 'border-bull/30' : sentiment === 'negative' ? 'border-bear/30' : 'border-[var(--border)]'

  const trendQs = quarters.slice(0, 4).reverse()

  const getActual = (q: CQ, normalizedName: string) => {
    const a = q.actuals.find(a => normalizeMetric(a.metric) === normalizedName)
    if (!a) return null
    const val = cleanValue(a.value)
    if (!val) return null
    return { value: val, yoy: cleanYoY(a.yoy_change) }
  }

  // Prioritized metrics — show these first, then any extras
  const PRIORITY_METRICS = ['Revenue', 'EBITDA', 'EBITDA Margin', 'PAT', 'PAT Margin']
  const allMetrics = Array.from(new Set(latest.actuals.map(a => normalizeMetric(a.metric))))
  const prioritized = PRIORITY_METRICS.filter(m => allMetrics.includes(m))
  const extras = allMetrics.filter(m => !PRIORITY_METRICS.includes(m))
  const metricNames = [...prioritized, ...extras].slice(0, 5)

  // Growth drivers from highlights
  const growthDrivers = latest.highlights.filter(h =>
    /store|plant|capex|capacity|expansion|launch|market share|utiliz|new product|new geograph|entering|commissioning/i.test(h)
  )
  const otherHighlights = latest.highlights.filter(h => !growthDrivers.includes(h))

  return (
    <div className={`rounded-xl border ${borderColor} bg-[var(--surface)] overflow-hidden`}>
      {/* Collapsed: compact summary */}
      <div onClick={() => setOpen(!open)} className="px-3 py-2.5 cursor-pointer hover:bg-[var(--surface-light)]/50 transition">
        <div className="flex items-center gap-2">
          <Link href={`/scan?symbol=${symbol}`} onClick={e => e.stopPropagation()}
            className="font-semibold text-body text-accent hover:underline">{symbol}</Link>
          <ToneBadge tone={latest.tone} />
          <div className="flex-1 min-w-0">
            <span className="text-label text-[var(--text-muted)] truncate block">{summary}</span>
          </div>
          {action && <span className="text-label font-medium flex-shrink-0">{action}</span>}
          <span className={`text-[var(--text-muted)] text-body transition flex-shrink-0 ${open ? 'rotate-180' : ''}`}>▾</span>
        </div>
      </div>

      {/* Expanded: full story */}
      {open && (
        <div className="px-3 py-3 border-t border-[var(--border)] space-y-4">

          {/* 1. Quarterly Trend Table — PROOF */}
          {trendQs.length >= 1 && metricNames.length > 0 && (
            <div className="overflow-x-auto -mx-1">
              <table className="w-full text-label" style={{ tableLayout: 'fixed' }}>
                <colgroup>
                  <col style={{ width: '90px' }} />
                  {trendQs.map((_, i) => <col key={i} />)}
                </colgroup>
                <thead>
                  <tr className="text-[var(--text-muted)]">
                    <th className="text-left py-1 font-normal"></th>
                    {trendQs.map((q, i) => (
                      <th key={i} className={`text-right py-1 px-1.5 font-medium ${i === trendQs.length - 1 ? 'text-[var(--text)] bg-[var(--surface-light)]/50 rounded-t' : ''}`}>
                        {q.quarter}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {metricNames.slice(0, 5).map(metric => {
                    const vals = trendQs.map(q => getActual(q, metric))
                    if (vals.filter(v => v).length < 1) return null
                    // Shorten long metric names
                    const shortName = metric.length > 12 ? metric.replace(/Same-Store Sales Growth \(SSSG\)/, 'SSSG').replace(/ Growth$/, '').replace(/from operations/, '') : metric
                    return (
                      <tr key={metric} className="border-t border-[var(--border)]/30">
                        <td className="py-1 text-[var(--text-muted)] truncate" title={metric}>{shortName}</td>
                        {vals.map((v, i) => (
                          <td key={i} className={`text-right py-1 px-1.5 font-mono text-[11px] ${i === vals.length - 1 ? 'text-[var(--text)] font-medium bg-[var(--surface-light)]/50' : 'text-[var(--text-muted)]'}`}>
                            {v ? (
                              <div>
                                <div>{v.value}</div>
                                {v.yoy && <div className={`text-[10px] ${v.yoy.includes('+') || (v.yoy.match(/^\d/) && !v.yoy.includes('-')) ? 'text-bull' : v.yoy.startsWith('-') ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{v.yoy}</div>}
                              </div>
                            ) : <span className="text-[var(--text-muted)]/30">—</span>}
                          </td>
                        ))}
                      </tr>
                    )
                  })}
                  {/* Tone row */}
                  <tr className="border-t border-[var(--border)]/30">
                    <td className="py-1 text-[var(--text-muted)]">Tone</td>
                    {trendQs.map((q, i) => (
                      <td key={i} className={`text-right py-1 px-1.5 text-[11px] ${i === trendQs.length - 1 ? 'bg-[var(--surface-light)]/50' : ''}`}>
                        <span className={q.tone === 'confident' ? 'text-bull' : q.tone === 'cautious' ? 'text-yellow-400' : q.tone === 'defensive' ? 'text-bear' : 'text-[var(--text-muted)]'}>{q.tone}</span>
                      </td>
                    ))}
                  </tr>
                  {/* Guidance row */}
                  <tr className="border-t border-[var(--border)]/30">
                    <td className="py-1 text-[var(--text-muted)]">Guidance</td>
                    {trendQs.map((q, i) => {
                      const g = q.guidance.find(g => /(revenue|sales|growth|aum|topline)/i.test(g.metric))
                      return (
                        <td key={i} className={`text-right py-1 px-1.5 font-mono text-[11px] ${i === trendQs.length - 1 ? 'text-accent font-medium bg-[var(--surface-light)]/50 rounded-b' : 'text-[var(--text-muted)]'}`}>
                          {g ? <div><div>{g.target}</div><div className="text-[9px] text-[var(--text-muted)] font-normal">{g.timeframe}</div></div> : '—'}
                        </td>
                      )
                    })}
                  </tr>
                </tbody>
              </table>
            </div>
          )}

          {/* 2. Guidance track record */}
          {latest.prev_guidance_met && latest.prev_guidance_met.length > 0 && (
            <div>
              <div className="text-label text-[var(--text-muted)] uppercase tracking-wide mb-1">Guidance vs Actual</div>
              {latest.prev_guidance_met.map((g, i) => (
                <div key={i} className="text-label flex items-center gap-2">
                  <span className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${g.verdict === 'beat' ? 'bg-bull' : g.verdict === 'missed' ? 'bg-bear' : 'bg-[var(--text-muted)]'}`} />
                  <span className="text-[var(--text-muted)]">{g.metric}: {g.guided} → {g.actual}</span>
                  <span className={`font-bold ${g.verdict === 'beat' ? 'text-bull' : g.verdict === 'missed' ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{g.verdict}</span>
                </div>
              ))}
            </div>
          )}

          {/* 3. Growth Drivers — WHY future growth */}
          {growthDrivers.length > 0 && (
            <div>
              <div className="text-label text-[var(--text-muted)] uppercase tracking-wide mb-1">Growth Drivers</div>
              {growthDrivers.map((d, i) => <div key={i} className="text-label text-bull/80">🚀 {d}</div>)}
            </div>
          )}

          {/* 4. Risks */}
          {latest.risks.length > 0 && (
            <div>
              <div className="text-label text-[var(--text-muted)] uppercase tracking-wide mb-1">Risks</div>
              {latest.risks.slice(0, 3).map((r, i) => <div key={i} className="text-label text-bear/70">⚠ {r}</div>)}
            </div>
          )}

          {/* 5. Key quote + transcript */}
          <div className="flex items-start gap-3">
            {latest.key_quote && (
              <div className="text-label italic text-[var(--text-muted)] border-l-2 border-accent/30 pl-2 flex-1 line-clamp-2">"{latest.key_quote}"</div>
            )}
            {latest.transcript_url && (
              <a href={latest.transcript_url} target="_blank" rel="noopener" className="text-label text-accent hover:underline flex-shrink-0">Transcript →</a>
            )}
          </div>
        </div>
      )}
    </div>
  )
}


// ── Main Page ────────────────────────────────────────────────────────────────
export default function InvestingPage() {
  const [tab, setTab] = useState<Tab>('updates')
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null)
  const [funds, setFunds] = useState<Map<string, Fund>>(new Map())
  const [concalls, setConcalls] = useState<Record<string, CQ[]>>({})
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
          fetchCDN<Record<string, CQ[]>>('api/concall_guidance.json').catch(() => ({})),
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

  // Upcoming results for portfolio stocks
  const upcomingResults = results
    .filter(r => pfSymbolSet.has(r.symbol))
    .map(r => ({ ...r, days: daysUntil(r.meeting_date) }))
    .filter(r => r.days >= 0 && r.days <= 30)
    .sort((a, b) => a.days - b.days)

  // All concall updates sorted by recency, portfolio first
  const allConcallEntries = Object.entries(concalls)
    .filter(([, qs]) => qs.length > 0)
    .sort((a, b) => {
      const aInPf = pfSymbolSet.has(a[0]) ? 0 : 1
      const bInPf = pfSymbolSet.has(b[0]) ? 0 : 1
      if (aInPf !== bInPf) return aInPf - bInPf
      return (b[1][0]?.quarter || '').localeCompare(a[1][0]?.quarter || '')
    })

  // ── UPDATES TAB ────────────────────────────────────────────────────────
  const updatesTab = (
    <div className="space-y-5">
      {/* Upcoming results */}
      {upcomingResults.length > 0 && (
        <div>
          <div className="text-label text-[var(--text-muted)] uppercase tracking-wide mb-2">📅 Results Coming Up</div>
          <div className="space-y-1">
            {upcomingResults.map(r => {
              const daysColor = r.days <= 1 ? 'text-bear font-bold' : r.days <= 3 ? 'text-yellow-400' : 'text-[var(--text-muted)]'
              const daysText = r.days === 0 ? 'Today' : r.days === 1 ? 'Tomorrow' : `${r.days}d`
              const cc = concalls[r.symbol]
              const latestTone = cc?.[0]?.tone
              return (
                <Link key={r.symbol} href={`/scan?symbol=${r.symbol}`}
                  className="flex items-center gap-3 px-3 py-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] hover:border-accent/20 transition">
                  <span className="font-semibold text-body min-w-[80px]">{r.symbol}</span>
                  {latestTone && <ToneBadge tone={latestTone} />}
                  <span className="text-label text-[var(--text-muted)] truncate flex-1">{r.company}</span>
                  <span className={`text-label font-mono ${daysColor}`}>{daysText}</span>
                </Link>
              )
            })}
          </div>
        </div>
      )}

      {/* Concall feed */}
      <div>
        <div className="text-label text-[var(--text-muted)] uppercase tracking-wide mb-2">📊 Concall Feed</div>
        {allConcallEntries.length === 0 ? (
          <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 text-center">
            <div className="text-title text-[var(--text-muted)] mb-1">No concall data yet</div>
            <div className="text-body text-[var(--text-muted)] opacity-60">Concalls are analyzed every 6 hours. Portfolio stocks are prioritized.</div>
          </div>
        ) : (
          <div className="space-y-2">
            {allConcallEntries.slice(0, 15).map(([sym, qs]) => (
              <FadeIn key={sym}>
                <ConcallCard symbol={sym} quarters={qs} fund={funds.get(sym)} />
              </FadeIn>
            ))}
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
                const changes = cc?.length ? analyzeChanges(cc) : null
                return (
                  <div key={s.symbol}>
                    <div onClick={() => setExpanded(isExp ? null : `pf_${s.symbol}`)}
                      className="flex items-center gap-2 px-3 py-2 cursor-pointer hover:bg-[var(--surface-light)]/50 transition">
                      <Link href={`/scan?symbol=${s.symbol}`} onClick={e => e.stopPropagation()}
                        className="font-semibold text-body text-accent hover:underline min-w-[80px]">{s.symbol}</Link>
                      {cc?.[0]?.tone && <ToneBadge tone={cc[0].tone} />}
                      {changes?.action && <span className="text-label">{changes.action}</span>}
                      <div className="flex-1" />
                      <div className="flex items-center gap-2 flex-shrink-0">
                        {f?.sales_growth_ttm != null && <span className={`font-mono text-label ${f.sales_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>S{f.sales_growth_ttm > 0 ? '+' : ''}{f.sales_growth_ttm}%</span>}
                        {f?.pe_ratio != null && <span className="font-mono text-label text-[var(--text-muted)]">PE {f.pe_ratio}</span>}
                        <span className={`text-[var(--text-muted)] text-body transition ${isExp ? 'rotate-180' : ''}`}>▾</span>
                      </div>
                    </div>
                    {isExp && cc?.length ? (
                      <div className="px-1 pb-1">
                        <ConcallCard symbol={s.symbol} quarters={cc} fund={f} defaultOpen />
                      </div>
                    ) : isExp && f ? (
                      <div className="px-3 py-3 bg-[var(--surface-light)]/30">
                        <div className="grid grid-cols-3 sm:grid-cols-5 gap-x-4 gap-y-1.5 text-body">
                          {f.market_cap != null && <div><span className="text-[var(--text-muted)] text-label">MCap</span><br/><span className="font-mono">{formatMcap(f.market_cap)}</span></div>}
                          {f.pe_ratio != null && <div><span className="text-[var(--text-muted)] text-label">PE</span><br/><span className="font-mono">{f.pe_ratio}</span></div>}
                          {f.opm_latest != null && <div><span className="text-[var(--text-muted)] text-label">OPM</span><br/><span className="font-mono">{f.opm_latest}%{f.opm_expanding ? ' ↑' : ''}</span></div>}
                          {f.sector && <div><span className="text-[var(--text-muted)] text-label">Sector</span><br/>{f.sector}</div>}
                        </div>
                        <div className="text-label text-[var(--text-muted)] mt-2">No concall data yet</div>
                      </div>
                    ) : null}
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
        Stocks not in portfolio that match the investor checklist — scored on future growth, market share, operating leverage, forward PEG.
      </div>
      {candidates.length === 0 ? (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6 text-center">
          <div className="text-title text-[var(--text-muted)] mb-1">Building data...</div>
          <div className="text-body text-[var(--text-muted)] opacity-60">Concalls are analyzed every 6 hours. Ideas appear as more stocks get coverage.</div>
        </div>
      ) : (
        <div className="space-y-2">
          {candidates.map((c, i) => {
            const isExp = expanded === `idea_${c.symbol}`
            const sentColor = c.checklist.includes('✅') ? 'border-bull/20' : c.checklist.includes('🟡') ? 'border-yellow-400/20' : 'border-[var(--border)]'
            return (
              <FadeIn key={c.symbol} delay={i * 30}>
                <div className={`rounded-xl border ${sentColor} bg-[var(--surface)] overflow-hidden`}>
                  <div onClick={() => setExpanded(isExp ? null : `idea_${c.symbol}`)}
                    className="flex items-center gap-2 px-3 py-2.5 cursor-pointer hover:bg-[var(--surface-light)]/50 transition">
                    <span className="text-label font-mono text-[var(--text-muted)] w-5">{i + 1}</span>
                    <Link href={`/scan?symbol=${c.symbol}`} onClick={e => e.stopPropagation()}
                      className="font-semibold text-body text-accent hover:underline">{c.symbol}</Link>
                    {c.tone && <ToneBadge tone={c.tone} />}
                    <div className="flex-1" />
                    {c.guided_growth != null && <span className="font-mono text-label text-bull">↑{c.guided_growth}%</span>}
                    {c.peg != null && <span className="font-mono text-label text-[var(--text-muted)]">PEG {c.peg}</span>}
                    <span className="text-label text-[var(--text-muted)]">{c.score}/{c.max_score}</span>
                    <span className={`text-[var(--text-muted)] text-body transition ${isExp ? 'rotate-180' : ''}`}>▾</span>
                  </div>
                  {isExp && (
                    <div className="px-3 py-2.5 border-t border-[var(--border)] space-y-1.5">
                      <div className="text-label text-[var(--text-muted)]">{c.sector} · PE {c.pe || '?'}</div>
                      {c.reasons.map((r, j) => <div key={j} className="text-label text-bull/80">✓ {r}</div>)}
                      {c.flags?.map((f, j) => <div key={j} className="text-label text-bear/80">{f}</div>)}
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
      <div className="flex items-center gap-1 mb-4 bg-[var(--surface)] rounded-xl p-1 border border-[var(--border)]">
        {([
          { key: 'updates' as Tab, label: 'Updates' },
          { key: 'portfolio' as Tab, label: 'Portfolio' },
          { key: 'ideas' as Tab, label: '🎯 Ideas' },
        ]).map(t => (
          <button key={t.key} onClick={() => { setTab(t.key); setExpanded(null) }}
            className={`flex-1 px-3 py-2 rounded-lg text-body font-medium transition ${
              tab === t.key ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'text-[var(--text-muted)] hover:text-[var(--text)]'
            }`}>{t.label}</button>
        ))}
      </div>
      {tab === 'updates' && updatesTab}
      {tab === 'portfolio' && portfolioTab}
      {tab === 'ideas' && ideasTab}
    </div>
  )
}
