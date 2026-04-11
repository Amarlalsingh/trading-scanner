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
  quarter: string; tone: string; tone_reasoning?: string; key_quote?: string; transcript_url?: string; company_summary?: string
  guidance: { metric: string; target: string; timeframe: string }[]
  actuals: { metric: string; value: string; yoy_change: string }[]
  highlights: string[]; risks: string[]
  growth_drivers?: { driver: string; category: string; impact: string }[]
  analyst_concerns?: string[]
  prev_guidance_met?: { metric: string; guided: string; actual: string; verdict: string }[]
}
interface ResultEntry { symbol: string; company: string; meeting_date: string }
interface Reaction { date: string; change_pct: number; vol_ratio: number; week_after?: number }
interface ResultHistory { avg_move: number; bias: string; up_ratio: string; reactions?: Reaction[] }
interface Candidate { symbol: string; score: number; max_score: number; checklist: string; reasons: string[]; flags: string[]; sector?: string; pe?: number; peg?: number; guided_growth?: number; tone?: string; trajectory?: string }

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

    if (latestG && prevG) {
      const delta = latestG.val - prevG.val
      if (delta > 3) positives += 2
      else if (delta < -3) negatives += 2
    } else if (prevG && !latestG) {
      negatives += 2
    } else if (latestG && !prevG) {
      if (revGrowth && latestG.val < revGrowth * 0.8) negatives++
      else positives++
    }

    const toneRank: Record<string, number> = { confident: 3, neutral: 2, cautious: 1, defensive: 0 }
    const tDelta = (toneRank[latest.tone] ?? 2) - (toneRank[prev.tone] ?? 2)
    if (tDelta > 0) positives++
    if (tDelta < -1) negatives++
  }

  if (revGrowth && revGrowth >= 20) positives++
  else if (revGrowth && revGrowth < 0) negatives++

  if (latest.prev_guidance_met?.length) {
    const beats = latest.prev_guidance_met.filter(g => g.verdict === 'beat').length
    const misses = latest.prev_guidance_met.filter(g => g.verdict === 'missed').length
    if (beats > misses) positives++
    if (misses > beats) negatives++
  }

  // Build a consistent one-line summary: guidance % + revenue % (if available)
  const parts: string[] = []
  if (latestG && /%|percent|double.digit|single.digit/i.test(latestG.text)) parts.push(`Guides ${latestG.text}`)
  if (revGrowth) parts.push(`Rev ${revGrowth > 0 ? '+' : ''}${revGrowth}%`)

  // Check for margin compression from actuals
  const marginActual = latest.actuals.find(a => /margin|opm/i.test(normalizeMetric(a.metric)))
  if (marginActual?.yoy_change) {
    const mChg = marginActual.yoy_change.match(/[+-]\d+/)
    if (mChg && parseInt(mChg[0]) < -2) negatives++
  }

  // Check risks for red flags (debt, competition)
  const riskText = (latest.risks || []).join(' ').toLowerCase()
  if (/high debt|leverage|debt.*(increas|ris)|overleverag/i.test(riskText)) negatives++
  if (/market share.*(loss|declin)|losing.*share|intense.*compet/i.test(riskText)) negatives++

  // Profit declining while revenue growing = margin problem
  const profitActual = latest.actuals.find(a => /^pat|net profit/i.test(normalizeMetric(a.metric)))
  if (profitActual?.yoy_change) {
    const pChg = profitActual.yoy_change.match(/[+-]\d+/)
    if (pChg && parseInt(pChg[0]) < -10) negatives++
  }

  const sentiment = positives > negatives ? 'positive' : negatives > positives ? 'negative' : 'neutral'
  let action: string | undefined
  if (sentiment === 'positive' && positives >= 2) action = 'Increase'
  else if (sentiment === 'negative' && negatives >= 2) action = 'Trim'

  return { summary: parts.join(' · '), sentiment, action }
}

function ToneBadge({ tone }: { tone: string }) {
  // Only show non-confident tones — confident is the default/expected state
  if (tone === 'confident') return null
  const cls = tone === 'cautious' ? 'bg-yellow-500/15 text-yellow-400' : tone === 'defensive' ? 'bg-bear/15 text-bear' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'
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


// ── Concall Row — click opens modal ──────────────────────────────────────────
function ConcallRow({ symbol, quarters, fund, resultHist, onSelect }: { symbol: string; quarters: CQ[]; fund?: Fund; resultHist?: ResultHistory; onSelect: () => void }) {
  const latest = quarters[0]
  if (!latest) return null
  const { sentiment, action } = analyzeChanges(quarters)
  const revGrowth = fund?.sales_growth_ttm ?? null
  const profitGrowth = fund?.profit_growth_ttm ?? null
  const leftBorder = sentiment === 'negative' ? 'border-l-2 border-l-bear/40' : sentiment === 'positive' ? 'border-l-2 border-l-bull/40' : ''

  return (
    <div onClick={onSelect}
      className={`grid grid-cols-[1fr_1fr_1fr_1fr_1fr] sm:grid-cols-[1fr_1fr_1fr_1fr_1fr] items-center px-3 py-2.5 cursor-pointer hover:bg-[var(--surface-light)]/50 transition border-t border-[var(--border)]/30 gap-2 ${leftBorder}`}>
      <Link href={`/scan?symbol=${symbol}`} onClick={e => e.stopPropagation()}
        className="font-semibold text-body text-accent hover:underline truncate">{symbol}</Link>
      <span className="font-mono text-label text-[var(--text-muted)] text-right hidden sm:block truncate">{(() => {
        const g = latest.guidance.find(g => /(revenue|sales|growth|aum|topline)/i.test(g.metric))
        return g && /%|percent|double.digit|single.digit/i.test(g.target) ? g.target : '—'
      })()}</span>
      <span className={`font-mono text-label text-right ${revGrowth && revGrowth > 0 ? 'text-bull' : revGrowth && revGrowth < 0 ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{revGrowth ? `${revGrowth > 0 ? '+' : ''}${revGrowth}%` : '—'}</span>
      <span className={`font-mono text-label text-right ${profitGrowth && profitGrowth > 0 ? 'text-bull' : profitGrowth && profitGrowth < 0 ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{profitGrowth ? `${profitGrowth > 0 ? '+' : ''}${profitGrowth}%` : '—'}</span>
      {resultHist ? (
        <span className={`font-mono text-label text-right hidden sm:block ${resultHist.bias === 'bullish' ? 'text-bull' : resultHist.bias === 'bearish' ? 'text-bear' : 'text-[var(--text-muted)]'}`}
          title={`Result day: ${resultHist.bias} bias, ${resultHist.up_ratio} up`}>±{resultHist.avg_move}%</span>
      ) : <span className="hidden sm:block" />}
    </div>
  )
}

// ── Concall Detail Modal ─────────────────────────────────────────────────────
function ConcallModal({ symbol, quarters, fund, resultHist, onClose }: { symbol: string; quarters: CQ[]; fund?: Fund; resultHist?: ResultHistory; onClose: () => void }) {
  const latest = quarters[0]
  if (!latest) return null
  const { action } = analyzeChanges(quarters)
  const trendQs = quarters.slice(0, 4).reverse()

  const getActual = (q: CQ, nm: string) => {
    const a = q.actuals.find(a => normalizeMetric(a.metric) === nm)
    if (!a) return null
    const val = cleanValue(a.value)
    return val ? { value: val, yoy: cleanYoY(a.yoy_change) } : null
  }

  const PRIORITY = ['Revenue', 'EBITDA', 'EBITDA Margin', 'PAT', 'PAT Margin']
  const allM = Array.from(new Set(latest.actuals.map(a => normalizeMetric(a.metric))))
  const metricNames = [...PRIORITY.filter(m => allM.includes(m)), ...allM.filter(m => !PRIORITY.includes(m))].slice(0, 5)

  const growthDrivers = (latest.growth_drivers || []).map(d => d.driver).filter(Boolean).slice(0, 4)

  return (
    <div className="fixed inset-0 z-[60] flex items-end sm:items-center justify-center bg-black/50 backdrop-blur-sm" onClick={onClose}>
      <div className="bg-[var(--bg)] border border-[var(--border)] rounded-t-2xl sm:rounded-2xl shadow-2xl w-full sm:w-[560px] max-h-[85vh] flex flex-col" onClick={e => e.stopPropagation()}>
        {/* Header */}
        <div className="flex items-center gap-2 px-4 py-3 border-b border-[var(--border)]">
          <Link href={`/scan?symbol=${symbol}`} className="text-title font-bold text-accent hover:underline">{symbol}</Link>
          <ToneBadge tone={latest.tone} />
          <span className="text-label text-[var(--text-muted)]">{latest.quarter}</span>
          <div className="flex-1" />
          {action && <span className={`text-label font-medium ${action === 'Increase' ? 'text-bull' : 'text-bear'}`}>{action}</span>}
          <button onClick={onClose} className="text-[var(--text-muted)] hover:text-[var(--text)] ml-2 text-lg">✕</button>
        </div>

        {/* Scrollable content */}
        <div className="overflow-y-auto scrollbar-hide px-4 py-3 space-y-4">
          {/* Trend table */}
          {metricNames.length > 0 && (
            <table className="w-full text-label" style={{ tableLayout: 'fixed' }}>
              <colgroup><col style={{ width: '95px' }} />{trendQs.map((_, i) => <col key={i} />)}</colgroup>
              <thead><tr className="text-[var(--text-muted)]">
                <th className="text-left py-1.5 font-normal"></th>
                {trendQs.map((q, i) => <th key={i} className={`text-right py-1.5 px-1.5 font-medium ${i === trendQs.length - 1 ? 'text-[var(--text)]' : ''}`}>{q.quarter}</th>)}
              </tr></thead>
              <tbody>
                {metricNames.map(metric => {
                  const vals = trendQs.map(q => getActual(q, metric))
                  if (vals.filter(v => v).length < 1) return null
                  const short = metric.replace('EBITDA Margin', 'EBITDA %').replace('PAT Margin', 'PAT %').replace(/Same-Store Sales Growth \(SSSG\)/, 'SSSG').replace(/ Growth$/, '').replace(/from operations/, '')
                  return (
                    <tr key={metric} className="border-t border-[var(--border)]/30">
                      <td className="py-1.5 text-[var(--text-muted)] truncate">{short}</td>
                      {vals.map((v, i) => (
                        <td key={i} className={`text-right py-1.5 px-1.5 font-mono text-[11px] ${i === vals.length - 1 ? 'text-[var(--text)] font-medium' : 'text-[var(--text-muted)]'}`}>
                          {v ? <span>{v.value}{v.yoy && <span className={`ml-1 text-[10px] ${v.yoy.includes('+') || (v.yoy.match(/^\d/) && !v.yoy.includes('-')) ? 'text-bull' : v.yoy.startsWith('-') ? 'text-bear' : ''}`}>{v.yoy}</span>}</span> : '—'}
                        </td>
                      ))}
                    </tr>)
                })}
                <tr className="border-t border-[var(--border)]/30">
                  <td className="py-1.5 text-[var(--text-muted)]">Guidance</td>
                  {trendQs.map((q, i) => {
                    const g = q.guidance.find(g => /(revenue|sales|growth|aum|topline)/i.test(g.metric))
                    return <td key={i} className={`text-right py-1.5 px-1.5 font-mono text-[11px] ${i === trendQs.length - 1 ? 'text-accent font-medium' : 'text-[var(--text-muted)]'}`}>{g ? `${g.target} ${g.timeframe}` : '—'}</td>
                  })}
                </tr>
              </tbody>
            </table>
          )}

          {/* Result day reactions */}
          {resultHist?.reactions && resultHist.reactions.length > 0 && (
            <div>
              <div className="text-label text-[var(--text-muted)] uppercase tracking-wide mb-1">Result Day · {resultHist.bias} · avg ±{resultHist.avg_move}%</div>
              <div className="space-y-1">
                {resultHist.reactions.slice(0, 6).map((r, i) => (
                  <div key={i} className="flex items-center gap-2 text-label">
                    <span className="text-[var(--text-muted)] font-mono w-[68px] text-[10px]">{r.date?.slice(0, 10)}</span>
                    <div className="flex-1 h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
                      <div className={`h-full rounded-full ${r.change_pct >= 0 ? 'bg-bull/50' : 'bg-bear/50'}`}
                        style={{ width: `${Math.min(Math.abs(r.change_pct) / Math.max(resultHist.avg_move * 2, 1) * 100, 100)}%` }} />
                    </div>
                    <span className={`font-mono w-[38px] text-right ${r.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}>{r.change_pct >= 0 ? '+' : ''}{r.change_pct}%</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Guidance vs Actual */}
          {latest.prev_guidance_met && latest.prev_guidance_met.length > 0 && (
            <div>
              <div className="text-label text-[var(--text-muted)] uppercase tracking-wide mb-1">Guidance vs Actual</div>
              {latest.prev_guidance_met.map((g, i) => (
                <div key={i} className="text-label flex items-center gap-2 py-0.5">
                  <span className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${g.verdict === 'beat' ? 'bg-bull' : g.verdict === 'missed' ? 'bg-bear' : 'bg-[var(--text-muted)]'}`} />
                  <span className="text-[var(--text-muted)]">{g.metric}: {g.guided} → {g.actual}</span>
                  <span className={`font-bold ${g.verdict === 'beat' ? 'text-bull' : g.verdict === 'missed' ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{g.verdict}</span>
                </div>
              ))}
            </div>
          )}

          {/* Growth Drivers */}
          {growthDrivers.length > 0 && (
            <div>
              <div className="text-label text-[var(--text-muted)] uppercase tracking-wide mb-1">Growth Drivers</div>
              {growthDrivers.map((d, i) => <div key={i} className="text-body text-bull/80 py-0.5">{d}</div>)}
            </div>
          )}

          {latest.company_summary && (
            <div>
              <div className="text-label text-[var(--text-muted)] uppercase tracking-wide mb-1">Business Snapshot</div>
              <div className="text-body text-[var(--text-muted)]">{latest.company_summary}</div>
            </div>
          )}

          {/* Risks */}
          {latest.risks.length > 0 && (
            <div>
              <div className="text-label text-[var(--text-muted)] uppercase tracking-wide mb-1">Risks</div>
              {latest.risks.slice(0, 3).map((r, i) => <div key={i} className="text-body text-bear/70 py-0.5">{r}</div>)}
            </div>
          )}

          {/* Key quote */}
          {latest.key_quote && (
            <div className="text-body italic text-[var(--text-muted)] border-l-2 border-accent/30 pl-3">"{latest.key_quote}"</div>
          )}

          {/* Transcript */}
          {latest.transcript_url && (
            <a href={latest.transcript_url} target="_blank" rel="noopener" className="text-label text-accent hover:underline block">View transcript →</a>
          )}
        </div>
      </div>
    </div>
  )
}

// ── Main Page ────────────────────────────────────────────────────────────────
export default function InvestingPage() {
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null)
  const [funds, setFunds] = useState<Map<string, Fund>>(new Map())
  const [concalls, setConcalls] = useState<Record<string, CQ[]>>({})
  const [results, setResults] = useState<ResultEntry[]>([])
  const [candidates, setCandidates] = useState<Candidate[]>([])
  const [resultHistory, setResultHistory] = useState<Record<string, ResultHistory>>({})
  const [selected, setSelected] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const load = async () => {
      try {
        const [marketData, fundList, cc, cal, rh] = await Promise.all([
          fetchCDN<{sector: string; data: any}[]>('api/market.json').catch(async () => {
            const r = await supabase.from('market_cache').select('sector, data').not('sector', 'like', '_sr_%')
            return (r.data || []) as any
          }),
          fetchCDN<Fund[]>('api/fundamentals.json').catch(() => []),
          fetchCDN<Record<string, CQ[]>>('api/concall_guidance.json').catch(() => ({})),
          fetchCDN<ResultEntry[]>('api/results.json').catch(() => []),
          fetchCDN<Record<string, ResultHistory>>('api/result_history.json').catch(() => ({})),
        ])
        const fm = new Map<string, Fund>()
        for (const f of fundList) fm.set(f.symbol, f)
        setFunds(fm)
        setConcalls(cc)
        setResults(cal)
        setResultHistory(rh)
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
        {[1,2,3].map(i => <div key={i} className="h-12 bg-[var(--surface-light)] rounded-xl" />)}
      </div>
    </div>
  )

  const allPfSymbols = portfolio ? [...portfolio.increase, ...portfolio.new, ...portfolio.hold, ...portfolio.trim, ...portfolio.eliminate] : []
  const pfSymbolSet = new Set(allPfSymbols.map(s => s.symbol))

  const upcomingResults = results
    .filter(r => pfSymbolSet.has(r.symbol))
    .map(r => ({ ...r, days: daysUntil(r.meeting_date) }))
    .filter(r => r.days >= 0 && r.days <= 7)
    .sort((a, b) => a.days - b.days)

  // Group by sentiment
  const GROUPS = [
    { key: 'strong', label: 'Strong', color: 'text-bull', bg: 'bg-bull/10' },
    { key: 'hold', label: 'Hold', color: 'text-[var(--text)]', bg: 'bg-[var(--surface-light)]' },
    { key: 'concern', label: 'Concern', color: 'text-bear', bg: 'bg-bear/10' },
    { key: 'nodata', label: 'Awaiting Analysis', color: 'text-[var(--text-muted)]', bg: 'bg-[var(--surface-light)]' },
  ] as const
  type GK = typeof GROUPS[number]['key']
  const grouped: Record<GK, { symbol: string; name: string; cc?: CQ[]; fund?: Fund }[]> = { strong: [], hold: [], concern: [], nodata: [] }

  for (const s of allPfSymbols) {
    if (search && !s.symbol.toLowerCase().includes(search.toLowerCase())) continue
    const cc = concalls[s.symbol]
    const f = funds.get(s.symbol)
    if (!cc?.length) { grouped.nodata.push({ ...s, fund: f }); continue }
    const { sentiment } = analyzeChanges(cc)
    if (sentiment === 'positive') grouped.strong.push({ ...s, cc, fund: f })
    else if (sentiment === 'negative') grouped.concern.push({ ...s, cc, fund: f })
    else grouped.hold.push({ ...s, cc, fund: f })
  }

  return (
    <div className="max-w-3xl mx-auto px-4 py-5 space-y-5">
      {/* Header */}
      <div className="flex items-center gap-3 mb-1">
        <h1 className="text-lg font-bold">Investing</h1>
        <div className="flex-1" />
        {portfolio && <span className="text-label text-[var(--text-muted)]">{allPfSymbols.length} stocks · {portfolio.updated}</span>}
      </div>
      <div className="flex items-center">
        <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search..."
          className="w-full px-2.5 py-1.5 rounded-lg text-label border border-[var(--border)] bg-[var(--surface)] focus:outline-none focus:border-accent" />
      </div>

      {/* Upcoming results */}
      {upcomingResults.length > 0 && (
        <div className="rounded-xl border border-yellow-400/30 bg-yellow-400/5 px-3 py-2">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-label font-medium text-yellow-400">Results</span>
            {upcomingResults.map(r => (
              <Link key={r.symbol} href={`/scan?symbol=${r.symbol}`} className="text-label font-medium text-accent hover:underline">
                {r.symbol} <span className={`font-mono ${r.days <= 1 ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{r.days === 0 ? 'Today' : r.days === 1 ? 'Tmrw' : `${r.days}d`}</span>
              </Link>
            ))}
          </div>
        </div>
      )}

      {/* Groups */}
      {GROUPS.map(g => {
        const stocks = grouped[g.key]
        if (!stocks.length) return null
        return (
          <div key={g.key}>
            <div className={`flex items-center gap-2 px-3 py-2 rounded-t-lg ${g.bg}`}>
              <span className={`font-semibold text-body ${g.color}`}>{g.label}</span>
              <span className="text-label text-[var(--text-muted)]">{stocks.length}</span>
            </div>
            <div className="border border-[var(--border)] border-t-0 rounded-b-lg bg-[var(--surface)]">
              {/* Column header */}
              {g.key !== 'nodata' && (
                <div className="grid grid-cols-[1fr_1fr_1fr_1fr_1fr] sm:grid-cols-[1fr_1fr_1fr_1fr_1fr] px-3 py-1.5 text-[10px] text-[var(--text-muted)] uppercase tracking-wider border-b border-[var(--border)]/50 gap-2">
                  <span>Symbol</span>
                  <span className="text-right hidden sm:block">Guidance</span>
                  <span className="text-right">Rev YOY</span>
                  <span className="text-right">Profit YOY</span>
                  <span className="text-right hidden sm:block">Result Day</span>
                </div>
              )}
              {stocks.map(s => {
                if (s.cc?.length) {
                  return <ConcallRow key={s.symbol} symbol={s.symbol} quarters={s.cc} fund={s.fund} resultHist={resultHistory[s.symbol]} onSelect={() => setSelected(s.symbol)} />
                }
                return (
                  <div key={s.symbol} className="grid grid-cols-[1fr_1fr_1fr_1fr_1fr] sm:grid-cols-[1fr_1fr_1fr_1fr_1fr] items-center px-3 py-2.5 border-t border-[var(--border)]/30 gap-2">
                    <Link href={`/scan?symbol=${s.symbol}`} className="font-semibold text-body text-accent hover:underline truncate">{s.symbol}</Link>
                    <span className="hidden sm:block" />
                    <span className={`font-mono text-label text-right ${(s.fund?.sales_growth_ttm ?? 0) > 0 ? 'text-bull' : (s.fund?.sales_growth_ttm ?? 0) < 0 ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{s.fund?.sales_growth_ttm ? `${s.fund.sales_growth_ttm > 0 ? '+' : ''}${s.fund.sales_growth_ttm}%` : '—'}</span>
                    <span className={`font-mono text-label text-right ${(s.fund?.profit_growth_ttm ?? 0) > 0 ? 'text-bull' : (s.fund?.profit_growth_ttm ?? 0) < 0 ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{s.fund?.profit_growth_ttm ? `${s.fund.profit_growth_ttm > 0 ? '+' : ''}${s.fund.profit_growth_ttm}%` : '—'}</span>
                    <span className="hidden sm:block" />
                  </div>
                )
              })}
            </div>
          </div>
        )
      })}

      {/* Ideas */}
      {candidates.length > 0 && (
        <div>
          <div className="flex items-center gap-2 px-3 py-2 rounded-t-lg bg-accent/10">
            <span className="font-semibold text-body text-accent">Ideas</span>
            <span className="text-label text-[var(--text-muted)]">{candidates.length}</span>
          </div>
          <div className="border border-[var(--border)] border-t-0 rounded-b-lg bg-[var(--surface)]">
            {candidates.map(c => {
              const cc = concalls[c.symbol]
              if (cc?.length) return <ConcallRow key={c.symbol} symbol={c.symbol} quarters={cc} fund={funds.get(c.symbol)} resultHist={resultHistory[c.symbol]} onSelect={() => setSelected(c.symbol)} />
              return (
                <div key={c.symbol} className="flex items-center px-3 py-2.5 border-t border-[var(--border)]/30">
                  <Link href={`/scan?symbol=${c.symbol}`} className="font-semibold text-body text-accent hover:underline w-[90px] flex-shrink-0">{c.symbol}</Link>
                  <span className="text-label text-[var(--text-muted)] truncate flex-1">{c.sector}</span>
                  <span className="text-label text-[var(--text-muted)]">{c.score}/{c.max_score}</span>
                </div>
              )
            })}
          </div>
        </div>
      )}

      {!portfolio && candidates.length === 0 && (
        <div className="text-center py-12 text-[var(--text-muted)]">No data yet</div>
      )}

      {/* Detail modal */}
      {selected && concalls[selected] && (
        <ConcallModal symbol={selected} quarters={concalls[selected]} fund={funds.get(selected)} resultHist={resultHistory[selected]} onClose={() => setSelected(null)} />
      )}
    </div>
  )
}
