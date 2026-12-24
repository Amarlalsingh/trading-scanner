'use client'
/**
 * Results page — upcoming earnings calendar + historical result reactions + concall analysis.
 *
 * Sections (share state — kept in one file intentionally):
 *   - Left panel  : Upcoming results list / History list with symbol search
 *   - Right panel : ResultDetail — reactions, QoQ tone, concall analysis, guidance track record
 */
import { useState, useEffect } from 'react'
import { fetchCDN } from '../lib/cdn'
import { supabase } from '../lib/supabase'
import { fetchUserWatchlist } from '../lib/user-api'
import Link from 'next/link'
import FadeIn from '../components/FadeIn'

interface ResultEntry { symbol: string; company: string; meeting_date: string }
interface Reaction { date: string; change_pct: number; vol_ratio: number; week_after?: number }
interface ResultHistory { reactions: Reaction[]; avg_move: number; bias: string; up_ratio: string; quarterly: any }
interface ConcallQuarter {
  quarter: string
  company_summary?: string
  tone: string
  tone_reasoning?: string
  key_quote?: string
  transcript_url?: string
  guidance: { metric: string; target: string; timeframe: string }[]
  actuals: { metric: string; value: string; yoy_change: string }[]
  growth_drivers?: { driver: string; category: string; impact: string }[]
  highlights: string[]
  risks: string[]
  analyst_concerns?: string[]
  prev_guidance_met?: { metric: string; guided: string; actual: string; verdict: string }[]
}
interface PriceData { symbol: string; close: number; prev_close: number }
interface SignalData { symbol: string; signal_type: string; pattern: string; confidence: number; drawing?: any; confirmations?: any }

function daysUntil(dateStr: string): number {
  try {
    const d = new Date(dateStr)
    const now = new Date()
    now.setHours(0, 0, 0, 0)
    return Math.round((d.getTime() - now.getTime()) / 86400000)
  } catch { return 999 }
}

function daysLabel(n: number): { text: string; color: string } {
  if (n === 0) return { text: 'Today', color: 'text-bear font-bold' }
  if (n === 1) return { text: 'Tomorrow', color: 'text-yellow-400 font-bold' }
  if (n <= 3) return { text: `In ${n} days`, color: 'text-yellow-400' }
  if (n <= 7) return { text: `In ${n} days`, color: 'text-[var(--text)]' }
  return { text: `In ${n} days`, color: 'text-[var(--text-muted)]' }
}

export default function Results() {
  const [results, setResults] = useState<ResultEntry[]>([])
  const [history, setHistory] = useState<Record<string, ResultHistory>>({})
  const [concalls, setConcalls] = useState<Record<string, ConcallQuarter[]>>({})
  const [prices, setPrices] = useState<Map<string, PriceData>>(new Map())
  const [signals, setSignals] = useState<Map<string, SignalData[]>>(new Map())
  const [watchlist, setWatchlist] = useState<Set<string>>(new Set())
  const [loading, setLoading] = useState(true)
  const [filter, setFilter] = useState<'watchlist' | 'all'>('watchlist')

  useEffect(() => {
    Promise.all([
      fetchCDN<ResultEntry[]>('api/results.json')
        .catch(() => supabase.from('result_calendar').select('*').order('meeting_date').then(r => r.data || [])),
      fetchCDN<Record<string, ResultHistory>>('api/result_history.json').catch(() => ({})),
      fetchCDN<Record<string, ConcallQuarter[]>>('api/concall_guidance.json').catch(() => ({})),
      fetchCDN<PriceData[]>('api/prices.json').catch(() => []),
      fetchCDN<SignalData[]>('api/signals.json').catch(() => []),
      fetchUserWatchlist().then(r => r.symbols.map(symbol => ({ symbol }))).catch(() => []),
    ]).then(([cal, hist, cc, px, sigs, wl]) => {
      setResults(cal)
      setHistory(hist)
      setConcalls(cc)
      const pm = new Map<string, PriceData>()
      for (const p of px) pm.set(p.symbol, p)
      setPrices(pm)
      const sm = new Map<string, SignalData[]>()
      for (const s of sigs) {
        const arr = sm.get(s.symbol) || []
        arr.push(s)
        sm.set(s.symbol, arr)
      }
      setSignals(sm)
      setWatchlist(new Set(wl.map((r: any) => r.symbol)))
      setLoading(false)
    })
  }, [])

  const today = new Date().toISOString().slice(0, 10)
  const parseDate = (d: string) => { try { return new Date(d).toISOString().slice(0, 10) } catch { return d } }

  // Sort by date, filter by watchlist
  const [view, setView] = useState<'upcoming' | 'history'>('upcoming')
  const [historySearch, setHistorySearch] = useState('')
  const [selectedSym, setSelectedSym] = useState<string | null>(null)

  const sorted = results
    .map(r => ({ ...r, _date: parseDate(r.meeting_date), _days: daysUntil(parseDate(r.meeting_date)) }))
    .filter(r => r._days >= 0)
    .filter(r => filter === 'all' || watchlist.has(r.symbol))
    .sort((a, b) => a._days - b._days)

  // Past results from history — symbols with reactions
  const historyEntries = Object.entries(history)
    .filter(([sym]) => filter === 'all' || watchlist.has(sym))
    .filter(([sym]) => !historySearch || sym.toLowerCase().includes(historySearch.toLowerCase()))
    .filter(([, h]) => h.reactions && h.reactions.length > 0)
    .sort((a, b) => {
      const aDate = a[1].reactions[0]?.date || ''
      const bDate = b[1].reactions[0]?.date || ''
      return bDate.localeCompare(aDate)
    })

  // Auto-switch to 'all' filter if watchlist has no results
  useEffect(() => {
    if (!loading && sorted.length === 0 && historyEntries.length === 0 && filter === 'watchlist') {
      setFilter('all')
    }
  }, [loading])
  const imminent = sorted.filter(r => r._days <= 3)
  const upcoming = sorted.filter(r => r._days > 3 && r._days <= 14)
  const later = sorted.filter(r => r._days > 14)

  if (loading) return <div className="flex items-center justify-center h-[80vh]">
    <div className="w-full max-w-md px-8 space-y-3">
      {Array.from({ length: 4 }).map((_, i) => (
        <div key={i} className="animate-pulse rounded-xl border border-[var(--border)] p-3 space-y-2">
          <div className="flex gap-3"><div className="w-20 h-4 bg-[var(--surface-light)] rounded" /><div className="flex-1" /><div className="w-10 h-4 bg-[var(--surface-light)] rounded" /></div>
          <div className="w-3/4 h-3 bg-[var(--surface-light)] rounded" />
        </div>
      ))}
    </div>
  </div>

  return (
    <div className="h-[calc(100vh-48px)] flex overflow-hidden">
      {/* Left: list */}
      <div className={`${selectedSym ? 'hidden md:flex' : 'flex'} flex-col w-full md:w-[340px] flex-shrink-0 border-r border-[var(--border)] overflow-y-auto scrollbar-hide`}>
      <div className="px-3 py-3 border-b border-[var(--border)] flex items-center gap-2 flex-wrap flex-shrink-0">
        <h1 className="text-lg font-semibold tracking-tight">Results</h1>
        {/* View toggle */}
        <div className="flex bg-[var(--surface)] rounded-lg p-0.5 border border-[var(--border)]">
          {(['upcoming', 'history'] as const).map(v => (
            <button key={v} onClick={() => setView(v)}
              className={`px-2.5 py-1 rounded-md text-label font-medium transition capitalize ${
                view === v ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'text-[var(--text-muted)]'
              }`}>{v === 'upcoming' ? `Upcoming (${sorted.length})` : `History (${historyEntries.length})`}</button>
          ))}
        </div>
        <div className="flex bg-[var(--surface)] rounded-lg p-0.5 border border-[var(--border)]">
          {(['watchlist', 'all'] as const).map(f => (
            <button key={f} onClick={() => setFilter(f)}
              className={`px-2.5 py-1 rounded-md text-label font-medium transition ${
                filter === f ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'text-[var(--text-muted)]'
              }`}>{f === 'watchlist' ? 'Watchlist' : 'All'}</button>
          ))}
        </div>
        {view === 'history' && (
          <input value={historySearch} onChange={e => setHistorySearch(e.target.value)}
            placeholder="Search symbol..."
            className="px-2.5 py-1 rounded-lg text-label border border-[var(--border)] bg-[var(--surface)] focus:outline-none focus:border-accent w-28" />
        )}
      </div>

      {view === 'upcoming' ? (
        sorted.length === 0 ? (
          <div className="text-center py-12 text-[var(--text-muted)]">
            <p className="text-title mb-2">{filter === 'watchlist' ? 'No upcoming results for watchlist stocks' : 'No upcoming results found'}</p>
            <p className="text-body opacity-60 mb-3">Result dates come from NSE and BSE filings, updated every trading day</p>
            <button onClick={() => setView('history')} className="text-accent text-body hover:underline">View past results →</button>
          </div>
        ) : (
          <div className="space-y-6">
            {imminent.length > 0 && (
              <ResultSection label="Imminent" sublabel="0-3 days" dot="bg-bear" entries={imminent}
                history={history} concalls={concalls} prices={prices} signals={signals} />
            )}
            {upcoming.length > 0 && (
              <ResultSection label="This week / next" sublabel="4-14 days" entries={upcoming}
                history={history} concalls={concalls} prices={prices} signals={signals} />
            )}
            {later.length > 0 && (
              <ResultSection label="Later" entries={later}
                history={history} concalls={concalls} prices={prices} signals={signals} />
            )}
          </div>
        )
      ) : (
        /* History view */
        historyEntries.length === 0 ? (
          <div className="text-center py-12 text-[var(--text-muted)]">
            <p className="text-title mb-2">No result history available</p>
            {filter === 'watchlist' && <button onClick={() => setFilter('all')} className="text-accent text-body hover:underline">View all →</button>}
          </div>
        ) : (
          <div className="space-y-2">
            {historyEntries.map(([sym, hist], i) => {
              const tone = concalls[sym]?.[0]?.tone
              const cc = concalls[sym]?.[0]
              const upCount = hist.reactions.filter(r => r.change_pct >= 0).length
              const totalCount = hist.reactions.length
              return (
                <FadeIn key={sym} delay={Math.min(i * 30, 300)}>
                  <HistoryCard sym={sym} hist={hist} cc={cc} allConcalls={concalls[sym]} tone={tone} upCount={upCount} totalCount={totalCount}
                    selected={selectedSym === sym} onSelect={() => setSelectedSym(sym === selectedSym ? null : sym)} />
                </FadeIn>
              )
            })}
          </div>
        )
      )}
      </div>{/* end left panel */}

      {/* Right: detail panel */}
      {selectedSym ? (
        <div className="flex-1 overflow-y-auto scrollbar-hide p-4">
          <ResultDetail sym={selectedSym} hist={history[selectedSym]} concalls={concalls[selectedSym]}
            price={prices.get(selectedSym)} sigs={signals.get(selectedSym)}
            onClose={() => setSelectedSym(null)} />
        </div>
      ) : (
        <div className="hidden md:flex flex-1 items-center justify-center text-[var(--text-muted)]">
          <div className="text-center">
            <div className="text-title mb-1">Select a stock</div>
            <div className="text-label opacity-60">Click any stock to see full analysis</div>
          </div>
        </div>
      )}
    </div>
  )
}

function getCredibility(pgm: any[]) {
  if (!pgm || pgm.length === 0) return { beats: 0, total: 0, color: '', icon: '' }
  const beats = pgm.filter((g: any) => g.verdict === 'beat').length
  const total = pgm.length
  const ratio = beats / total
  const color = ratio >= 0.6 ? 'text-bull' : ratio <= 0.3 ? 'text-bear' : 'text-yellow-400'
  const icon = beats === total ? 'beat all' : beats === 0 ? 'missed all' : ('beat ' + beats + '/' + total)
  return { beats, total, color, icon }
}

function HistoryCard({ sym, hist, cc, allConcalls, tone, upCount, totalCount, selected, onSelect }: {
  sym: string; hist: ResultHistory; cc?: ConcallQuarter; allConcalls?: ConcallQuarter[]; tone?: string
  upCount: number; totalCount: number; selected?: boolean; onSelect?: () => void
}) {
  const cred = getCredibility(cc?.prev_guidance_met || [])
  const toneChange = allConcalls && allConcalls.length >= 2 ? (() => {
    const sq = [...allConcalls].sort((a, b) => a.quarter.localeCompare(b.quarter))
    const prev = sq[sq.length - 2], curr = sq[sq.length - 1]
    return prev.tone !== curr.tone ? prev.tone + ' → ' + curr.tone : null
  })() : null

  return (
    <div onClick={onSelect}
      className={`flex items-center gap-2 px-3 py-2.5 cursor-pointer border-l-2 transition ${
        selected ? 'bg-[var(--surface-light)] border-accent' : 'border-transparent hover:bg-[var(--surface-light)]/50'
      }`}>
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-1.5">
          <span className="text-body font-semibold">{sym}</span>
          {tone && <span className={`text-label px-1 rounded ${
            tone === 'confident' ? 'bg-bull/10 text-bull' : tone === 'cautious' ? 'bg-yellow-400/10 text-yellow-400' : tone === 'defensive' ? 'bg-bear/10 text-bear' : 'text-[var(--text-muted)]'
          }`}>{tone}</span>}
          {cred.total > 0 && <span className={`text-label hidden sm:inline ${cred.color}`}>{cred.icon}</span>}
        </div>
        {toneChange && <div className="text-label text-[var(--text-muted)] truncate">{toneChange}</div>}
      </div>
      <div className="flex gap-0.5 flex-shrink-0">
        {hist.reactions.slice(0, 3).map((r, j) => (
          <span key={j} className={`text-label font-mono px-1 rounded ${r.change_pct >= 0 ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear'}`}>
            {r.change_pct >= 0 ? '+' : ''}{r.change_pct}%
          </span>
        ))}
      </div>
      <span className="text-label text-[var(--text-muted)] flex-shrink-0">±{hist.avg_move}%</span>
    </div>
  )
}

function ResultDetail({ sym, hist, concalls, price, sigs, onClose }: {
  sym: string; hist?: ResultHistory; concalls?: ConcallQuarter[]
  price?: PriceData; sigs?: SignalData[]; onClose: () => void
}) {
  const cc = concalls?.[0]
  const cred = getCredibility(cc?.prev_guidance_met || [])
  const changePct = price?.prev_close ? Math.round((price.close - price.prev_close) / price.prev_close * 1000) / 10 : null
  const topSignal = sigs?.sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0))?.[0]
  return (
    <div className="max-w-2xl">
      <div className="flex items-center gap-3 mb-5">
        <button onClick={onClose} className="md:hidden text-[var(--text-muted)] hover:text-[var(--text)] mr-1">←</button>
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-lg font-bold">{sym}</h2>
            {price && <span className="font-mono text-body">₹{price.close.toLocaleString('en-IN')}</span>}
            {changePct != null && <span className={`font-mono text-label ${changePct >= 0 ? 'text-bull' : 'text-bear'}`}>{changePct >= 0 ? '+' : ''}{changePct}%</span>}
          </div>
          {topSignal && <div className="text-label text-[var(--text-muted)]">Pattern: <span className={topSignal.signal_type === 'BUY' ? 'text-bull' : 'text-bear'}>{topSignal.pattern}</span><Link href={'/scan?symbol=' + sym} className="ml-2 text-accent hover:underline">View chart →</Link></div>}
        </div>
      </div>
      {hist && hist.reactions.length > 0 && (
        <div className="mb-5">
          <div className="text-label font-semibold text-[var(--text-muted)] uppercase tracking-wide mb-2">Result Day History · {hist.bias} bias · avg ±{hist.avg_move}% · {hist.up_ratio} up</div>
          <div className="space-y-1.5">
            {hist.reactions.map((r, j) => (
              <div key={j} className="grid text-label" style={{ gridTemplateColumns: '88px 1fr 52px 56px', gap: '8px', alignItems: 'center' }}>
                <span className="text-[var(--text-muted)] font-mono text-[10px]">{r.date?.slice(0, 10)}</span>
                <div className="h-2 bg-[var(--surface-light)] rounded-full overflow-hidden">
                  <div className={`h-full rounded-full ${r.change_pct >= 0 ? 'bg-bull/60' : 'bg-bear/60'}`} style={{ width: `${Math.min(Math.abs(r.change_pct) / Math.max(hist.avg_move * 2, 1) * 100, 100)}%` }} />
                </div>
                <span className={`font-mono text-right ${r.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}>{r.change_pct >= 0 ? '+' : ''}{r.change_pct}%</span>
                <span className="text-[var(--text-muted)] text-right text-[10px]">{r.vol_ratio > 1.5 ? r.vol_ratio + 'x vol' : ''}</span>
              </div>
            ))}
          </div>
        </div>
      )}
      {concalls && concalls.length >= 2 && (
        <div className="mb-5">
          <div className="text-label font-semibold text-[var(--text-muted)] uppercase tracking-wide mb-2">Management Tone Trend</div>
          <div className="flex items-center gap-2 flex-wrap">
            {[...concalls].sort((a, b) => a.quarter.localeCompare(b.quarter)).map((q, i, arr) => (
              <div key={i} className="flex items-center gap-2">
                <div className="text-center">
                  <div className={`text-label px-2 py-1 rounded font-medium ${q.tone === 'confident' ? 'bg-bull/10 text-bull' : q.tone === 'cautious' ? 'bg-yellow-400/10 text-yellow-400' : q.tone === 'defensive' ? 'bg-bear/10 text-bear' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'}`}>{q.tone}</div>
                  <div className="text-label text-[var(--text-muted)] mt-0.5">{q.quarter}</div>
                </div>
                {i < arr.length - 1 && <span className="text-[var(--text-muted)]">→</span>}
              </div>
            ))}
          </div>
        </div>
      )}
      {cc && (
        <div className="space-y-4">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-label font-semibold">Last Concall — {cc.quarter}</span>
            {cc.transcript_url && <a href={cc.transcript_url} target="_blank" rel="noopener" className="text-label text-accent hover:underline">PDF ↗</a>}
            <span className={`text-label px-1.5 py-0.5 rounded font-medium ml-auto ${cc.tone === 'confident' ? 'bg-bull/10 text-bull' : cc.tone === 'cautious' ? 'bg-yellow-400/10 text-yellow-400' : cc.tone === 'defensive' ? 'bg-bear/10 text-bear' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'}`}>{cc.tone}</span>
            {cred.total > 0 && <span className={`text-label px-1.5 py-0.5 rounded font-medium ${cred.color}`}>{cred.icon} guidance</span>}
          </div>
          {cc.company_summary && <p className="text-label text-[var(--text-muted)]">{cc.company_summary}</p>}
          {cc.key_quote && <div className="border-l-2 border-accent/40 pl-3"><p className="text-label text-[var(--text-muted)] italic">"{cc.key_quote}"</p></div>}
          {cc.tone_reasoning && <p className="text-label text-[var(--text-muted)]">{cc.tone_reasoning}</p>}
          {cc.actuals?.length > 0 && (
            <div>
              <div className="text-label text-[var(--text-muted)] mb-1.5">Latest Numbers</div>
              {cc.actuals.map((a: any, k: number) => (
                <div key={k} className="flex items-baseline justify-between gap-3 text-label py-0.5">
                  <span className="text-[var(--text-muted)] flex-1 truncate">{a.metric}</span>
                  <span className="font-mono">{a.value}</span>
                  {a.yoy_change && <span className={`font-mono text-[10px] ${String(a.yoy_change).startsWith('+') ? 'text-bull' : String(a.yoy_change).startsWith('-') ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{a.yoy_change}</span>}
                </div>
              ))}
            </div>
          )}
          {cc.prev_guidance_met && cc.prev_guidance_met.length > 0 && (
            <div>
              <div className="text-label text-[var(--text-muted)] mb-1.5">Guidance Track Record</div>
              {cc.prev_guidance_met.map((g: any, k: number) => (
                <div key={k} className="flex items-center gap-2 text-label py-0.5">
                  <span className={g.verdict === 'beat' ? 'text-bull' : g.verdict === 'missed' ? 'text-bear' : 'text-yellow-400'}>{g.verdict === 'beat' ? '✓' : g.verdict === 'missed' ? '✗' : '~'}</span>
                  <span className="text-[var(--text-muted)] flex-1 truncate">{g.metric}</span>
                  <span className="font-mono text-[var(--text-muted)]">guided {g.guided}</span>
                  <span className="text-[var(--text-muted)]">→</span>
                  <span className={`font-mono ${g.verdict === 'beat' ? 'text-bull' : g.verdict === 'missed' ? 'text-bear' : ''}`}>{g.actual}</span>
                </div>
              ))}
            </div>
          )}
          {cc.guidance?.length > 0 && (
            <div>
              <div className="text-label text-[var(--text-muted)] mb-1.5">Forward Guidance</div>
              {cc.guidance.map((g: any, k: number) => (
                <div key={k} className="flex gap-3 text-label py-0.5">
                  <span className="text-[var(--text-muted)] flex-1">{g.metric}</span>
                  <span className="font-mono">{g.target}</span>
                  {g.timeframe && <span className="text-[var(--text-muted)] text-[10px]">{g.timeframe}</span>}
                </div>
              ))}
            </div>
          )}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            {cc.analyst_concerns && cc.analyst_concerns.length > 0 && (
              <div>
                <div className="text-label text-[var(--text-muted)] mb-1">Analyst Concerns</div>
                {cc.analyst_concerns.map((c: string, k: number) => <div key={k} className="text-label text-yellow-400/80 py-0.5 flex gap-1.5"><span>?</span>{c}</div>)}
              </div>
            )}
            {cc.highlights?.length > 0 && (
              <div>
                <div className="text-label text-[var(--text-muted)] mb-1">Highlights</div>
                {cc.highlights.slice(0, 3).map((h: string, k: number) => <div key={k} className="text-label text-[var(--text-muted)] py-0.5 flex gap-1.5"><span className="text-bull">•</span>{h}</div>)}
              </div>
            )}
            {cc.growth_drivers && cc.growth_drivers.length > 0 && (
              <div>
                <div className="text-label text-[var(--text-muted)] mb-1">Growth Drivers</div>
                {cc.growth_drivers.slice(0, 3).map((d, k) => <div key={k} className="text-label text-[var(--text-muted)] py-0.5 flex gap-1.5"><span className="text-bull">↗</span>{d.driver}</div>)}
              </div>
            )}
            {cc.risks?.length > 0 && (
              <div>
                <div className="text-label text-[var(--text-muted)] mb-1">Risks</div>
                {cc.risks.slice(0, 3).map((r: string, k: number) => <div key={k} className="text-label text-bear/70 py-0.5 flex gap-1.5"><span>⚠</span>{r}</div>)}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
function ResultSection({ label, sublabel, dot, entries, history, concalls, prices, signals }: {
  label: string; sublabel?: string; dot?: string
  entries: (ResultEntry & { _days: number })[]
  history: Record<string, ResultHistory>
  concalls: Record<string, ConcallQuarter[]>
  prices: Map<string, PriceData>
  signals: Map<string, SignalData[]>
}) {
  return (
    <div>
      <div className="flex items-center gap-2 mb-2 px-1">
        {dot && <div className={`w-1.5 h-1.5 rounded-full ${dot} animate-pulse`} />}
        <span className="text-body font-semibold uppercase tracking-wide text-[var(--text-muted)]">{label}</span>
        {sublabel && <span className="text-label text-[var(--text-muted)] opacity-50">{sublabel}</span>}
        <span className="text-label text-[var(--text-muted)] opacity-50">{entries.length}</span>
      </div>
      <div className="space-y-2">
        {entries.map((r, i) => (
          <FadeIn key={i} delay={Math.min(i * 40, 300)}>
            <BriefingCard entry={r} hist={history[r.symbol]} concall={concalls[r.symbol]}
              price={prices.get(r.symbol)} sigs={signals.get(r.symbol)} />
          </FadeIn>
        ))}
      </div>
    </div>
  )
}

function BriefingCard({ entry, hist, concall, price, sigs }: {
  entry: ResultEntry & { _days: number }
  hist?: ResultHistory
  concall?: ConcallQuarter[]
  price?: PriceData
  sigs?: SignalData[]
}) {
  const [expanded, setExpanded] = useState(false)
  const latest = concall?.[0]
  const dl = daysLabel(entry._days)
  const changePct = price?.prev_close ? Math.round((price.close - price.prev_close) / price.prev_close * 1000) / 10 : null
  const topSignal = sigs?.sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0))?.[0]
  const conf = topSignal?.confirmations

  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] overflow-hidden">
      {/* Header — always visible */}
      <div className="flex items-center gap-3 p-3 cursor-pointer hover:bg-[var(--surface-light)] transition"
        onClick={() => setExpanded(!expanded)}>
        <div className="min-w-[80px]">
          <Link href={`/scan?symbol=${entry.symbol}`} onClick={e => e.stopPropagation()}
            className="text-title font-semibold hover:text-accent transition">{entry.symbol}</Link>
          <div className={`text-label ${dl.color}`}>{dl.text}</div>
        </div>

        {/* Quick stats row */}
        <div className="flex-1 flex items-center gap-3 overflow-hidden">
          {/* Price */}
          {price && (
            <div className="text-right">
              <div className="font-mono text-body">₹{price.close.toLocaleString('en-IN')}</div>
              {changePct != null && <div className={`font-mono text-label ${changePct >= 0 ? 'text-bull' : 'text-bear'}`}>{changePct >= 0 ? '+' : ''}{changePct}%</div>}
            </div>
          )}

          {/* Reaction history mini badges */}
          {hist?.reactions && hist.reactions.length > 0 && (
            <div className="hidden sm:flex items-center gap-0.5">
              {hist.reactions.slice(0, 4).map((r, i) => (
                <span key={i} className={`text-label font-mono px-1 rounded ${
                  r.change_pct >= 0 ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear'
                }`}>{r.change_pct >= 0 ? '+' : ''}{r.change_pct}%</span>
              ))}
            </div>
          )}

          {/* Tone badge */}
          {latest && (
            <span className={`text-label px-1.5 py-0.5 rounded font-medium hidden sm:inline ${
              latest.tone === 'confident' ? 'bg-bull/10 text-bull' :
              latest.tone === 'cautious' ? 'bg-yellow-400/10 text-yellow-400' :
              latest.tone === 'defensive' ? 'bg-bear/10 text-bear' :
              'bg-[var(--surface-light)] text-[var(--text-muted)]'
            }`}>{latest.tone}</span>
          )}
        </div>

        {/* Avg move */}
        {hist?.avg_move ? (
          <div className="text-right min-w-[50px]">
            <div className="text-label text-[var(--text-muted)]">Avg move</div>
            <div className="font-mono text-body font-semibold">±{hist.avg_move}%</div>
          </div>
        ) : null}

        <span className={`text-[var(--text-muted)] text-body transition flex-shrink-0 ${expanded ? 'rotate-180' : ''}`}>▼</span>
      </div>

      {/* Expanded briefing */}
      {expanded && (
        <div className="px-3 pb-3 pt-1 border-t border-[var(--border)] space-y-3">

          {/* Pre-result setup */}
          {conf && (
            <div>
              <div className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-1.5">Pre-Result Setup</div>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-body">
                {conf.rsi != null && (
                  <span className="text-[var(--text-muted)]">RSI <span className={`font-mono ${conf.rsi > 70 ? 'text-bear' : conf.rsi < 30 ? 'text-bull' : 'text-[var(--text)]'}`}>{conf.rsi}</span></span>
                )}
                {conf.trend_template_score != null && (
                  <span className="text-[var(--text-muted)]">Trend <span className={`font-mono ${conf.trend_template_score >= 5 ? 'text-bull' : ''}`}>{conf.trend_template_score}/7</span></span>
                )}
                {conf.volume_ratio != null && (
                  <span className="text-[var(--text-muted)]">Vol <span className="font-mono">{conf.volume_ratio}x</span></span>
                )}
                {conf.pct_from_high != null && (
                  <span className="text-[var(--text-muted)]">From 52W high <span className={`font-mono ${Math.abs(conf.pct_from_high) < 10 ? 'text-bull' : 'text-bear'}`}>{conf.pct_from_high}%</span></span>
                )}
                {topSignal?.pattern && (
                  <span className="text-[var(--text-muted)]">Pattern <span className="text-[var(--text)]">{topSignal.pattern}</span></span>
                )}
              </div>
            </div>
          )}

          {/* Result day history */}
          {hist?.reactions && hist.reactions.length > 0 && (
            <div>
              <div className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-1.5">Result Day History</div>
              <div className="space-y-1">
                {hist.reactions.map((r, i) => (
                  <div key={i} className="flex items-center gap-2 text-body">
                    <span className="text-[var(--text-muted)] font-mono w-[72px] text-label">{r.date}</span>
                    <div className="flex-1 h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
                      <div className={`h-full rounded-full ${r.change_pct >= 0 ? 'bg-bull/50' : 'bg-bear/50'}`}
                        style={{ width: `${Math.min(Math.abs(r.change_pct) / Math.max(hist.avg_move * 2, 1) * 100, 100)}%` }} />
                    </div>
                    <span className={`font-mono w-[42px] text-right ${r.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}>
                      {r.change_pct >= 0 ? '+' : ''}{r.change_pct}%
                    </span>
                    {r.week_after != null && (
                      <span className={`font-mono text-label w-[52px] text-right ${r.week_after >= 0 ? 'text-bull/60' : 'text-bear/60'}`}>
                        1w: {r.week_after >= 0 ? '+' : ''}{r.week_after}%
                      </span>
                    )}
                  </div>
                ))}
              </div>
              <div className="flex gap-4 mt-1.5 text-label text-[var(--text-muted)]">
                <span>Avg: <span className="font-mono font-semibold text-[var(--text)]">±{hist.avg_move}%</span></span>
                <span>Bias: <span className={`font-semibold ${hist.bias === 'bullish' ? 'text-bull' : hist.bias === 'bearish' ? 'text-bear' : ''}`}>{hist.bias} ({hist.up_ratio})</span></span>
              </div>
            </div>
          )}

          {/* Quarterly trend */}
          {hist?.quarterly && (Object.keys(hist.quarterly).length > 0) && (
            <div>
              <div className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-1.5">Quarterly Trend</div>
              <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-body">
                {hist.quarterly.sales_growth_ttm != null && (
                  <div className="flex justify-between"><span className="text-[var(--text-muted)]">Revenue TTM</span><span className={`font-mono ${hist.quarterly.sales_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{hist.quarterly.sales_growth_ttm}%</span></div>
                )}
                {hist.quarterly.profit_growth_ttm != null && (
                  <div className="flex justify-between"><span className="text-[var(--text-muted)]">Profit TTM</span><span className={`font-mono ${hist.quarterly.profit_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{hist.quarterly.profit_growth_ttm}%</span></div>
                )}
                {hist.quarterly.opm_latest != null && (
                  <div className="flex justify-between"><span className="text-[var(--text-muted)]">OPM</span><span className="font-mono">{hist.quarterly.opm_latest}%{hist.quarterly.opm_expanding ? ' ↑' : ''}</span></div>
                )}
              </div>
            </div>
          )}

          {/* Concall guidance */}
          {latest && (
            <div>
              <div className="flex items-center gap-2 mb-1.5">
                <span className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)]">Last Concall — {latest.quarter}</span>
                <span className={`text-label px-1.5 py-0.5 rounded font-medium ${
                  latest.tone === 'confident' ? 'bg-bull/10 text-bull' :
                  latest.tone === 'cautious' ? 'bg-yellow-400/10 text-yellow-400' :
                  latest.tone === 'defensive' ? 'bg-bear/10 text-bear' :
                  'bg-[var(--surface-light)] text-[var(--text-muted)]'
                }`}>{latest.tone}</span>
              </div>
              {latest.tone_reasoning && <div className="text-label text-[var(--text-muted)] mb-2 italic">{latest.tone_reasoning}</div>}
              {latest.prev_guidance_met && latest.prev_guidance_met.length > 0 && (
                <div className="mb-2">
                  <div className="text-label text-[var(--text-muted)] mb-1">Guidance vs Actual</div>
                  {latest.prev_guidance_met.map((g, i) => (
                    <div key={i} className="text-body flex items-center gap-2 py-0.5">
                      <span className={`text-label w-4 ${g.verdict === 'beat' ? 'text-bull' : g.verdict === 'missed' ? 'text-bear' : 'text-yellow-400'}`}>
                        {g.verdict === 'beat' ? '✓' : g.verdict === 'missed' ? '✗' : '—'}
                      </span>
                      <span className="text-[var(--text-muted)]">{g.metric}:</span>
                      <span className="font-mono text-[var(--text-muted)]">guided {g.guided}</span>
                      <span className="text-[var(--text-muted)]">→</span>
                      <span className={`font-mono ${g.verdict === 'beat' ? 'text-bull' : g.verdict === 'missed' ? 'text-bear' : ''}`}>{g.actual}</span>
                    </div>
                  ))}
                </div>
              )}
              {latest.guidance.length > 0 && (
                <div className="mb-2">
                  <div className="text-label text-[var(--text-muted)] mb-1">Forward Guidance</div>
                  {latest.guidance.map((g, i) => (
                    <div key={i} className="text-body flex gap-2 py-0.5">
                      <span className="text-[var(--text-muted)]">{g.metric}</span>
                      <span className="font-mono">{g.target}</span>
                      {g.timeframe && <span className="text-label text-[var(--text-muted)]">({g.timeframe})</span>}
                    </div>
                  ))}
                </div>
              )}
              {latest.highlights.length > 0 && (
                <div className="mb-2">
                  {latest.highlights.map((h, i) => (
                    <div key={i} className="text-body text-[var(--text-muted)] py-0.5">• {h}</div>
                  ))}
                </div>
              )}
              {latest.risks.length > 0 && (
                <div>
                  {latest.risks.map((r, i) => (
                    <div key={i} className="text-body text-bear/70 py-0.5">⚠ {r}</div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
