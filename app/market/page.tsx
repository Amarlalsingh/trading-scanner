'use client'

import { useState, useEffect, useRef } from 'react'
import { supabase } from '../lib/supabase'
import { fetchCDN } from '../lib/cdn'
import { usePrefs } from '../lib/prefs'
import Link from 'next/link'

interface Sector { sector: string; close: number; daily_change: number; pe: number | null; weekly_changes: number[]; avg_weekly: number; momentum?: number }
interface StockRS { symbol: string; price: number; rs: number; rs_periods?: Record<string, number>; stock_change: number; nifty_change: number; changes: { '1w'?: number; '1m'?: number; '3m'?: number; '6m'?: number; '1y'?: number }; sector?: string; mcap?: number }
interface Breadth { total: number; above_200_sma: number; above_200_pct: number; above_50_sma: number; above_50_pct: number; new_52w_highs: number; new_52w_lows: number; date?: string }
interface StockPreview { symbol: string; price?: number; change_pct?: number; signals: any[]; confirmations?: any; stage2_weeks?: number; stage2_since?: string; fundamentals?: any; sr_levels?: any[] }

type StrengthFilter = 'all' | 'watchlist' | string

function IndexRow({ s }: { s: Sector }) {
  let name = s.sector.replace(/^(Nifty |NIFTY )/, '')
  if (/^\d/.test(name)) name = 'NIFTY ' + name
  const isBenchmark = s.sector === 'Nifty 50'
  return (
    <div className={`rounded-xl border border-[var(--border)] bg-[var(--surface)] p-2.5 ${isBenchmark ? 'border-accent/20' : ''}`}>
      <div className="flex items-center gap-2">
        <span className={`text-xs flex-1 ${isBenchmark ? 'font-semibold' : ''}`}>{name}</span>
        <div className="text-right w-[40px]">
          <div className="text-[8px] text-[var(--text-muted)]">1D</div>
          <div className={`font-mono text-[11px] tabular-nums ${s.daily_change >= 0 ? 'text-bull' : 'text-bear'}`}>{s.daily_change}%</div>
        </div>
        <div className="text-right w-[40px]">
          <div className="text-[8px] text-[var(--text-muted)]">1W</div>
          <div className={`font-mono text-[11px] font-semibold tabular-nums ${(s.weekly_changes?.[0] ?? 0) >= 0 ? 'text-bull' : 'text-bear'}`}>{s.weekly_changes?.[0] ?? 0}%</div>
        </div>
        {s.momentum != null && s.momentum !== 0 && (
          <span className={`text-[9px] ${s.momentum > 0 ? 'text-bull/60' : 'text-bear/60'}`}>{s.momentum > 0 ? '↑' : '↓'}</span>
        )}
      </div>
    </div>
  )
}

function Gauge({ value, label, sub }: { value: number; label: string; sub?: string }) {
  const color = value >= 60 ? 'bg-bull/70' : value >= 40 ? 'bg-yellow-400/70' : 'bg-bear/70'
  return (
    <div className="flex-1 min-w-[100px]">
      <div className="flex justify-between text-[11px] mb-1">
        <span className="text-[var(--text-muted)]">{label}</span>
        <span className="font-mono font-semibold">{value}%</span>
      </div>
      <div className="h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
        <div className={`h-full rounded-full transition-all duration-500 ${color}`} style={{ width: `${value}%` }} />
      </div>
      {sub && <div className="text-[10px] text-[var(--text-muted)] mt-0.5 opacity-60">{sub}</div>}
    </div>
  )
}

export default function Market() {
  const [sectors, setSectors] = useState<Sector[]>([])
  const [watchlistRS, setWatchlistRS] = useState<StockRS[]>([])
  const [topRS, setTopRS] = useState<StockRS[]>([])
  const [sectorRS, setSectorRS] = useState<Record<string, StockRS[]>>({})
  const [breadth, setBreadth] = useState<Breadth | null>(null)
  const [breadthHistory, setBreadthHistory] = useState<Breadth[]>([])
  const [rsFilter, setRsFilter] = useState<StrengthFilter>('watchlist')
  const [rsPeriod, setRsPeriod] = useState<string>('3m')
  const [minMcap, setMinMcap] = useState<number>(0)
  const [mobileTab, setMobileTab] = useState<'overview' | 'stocks'>('overview')
  const [preview, setPreview] = useState<StockPreview | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [lastUpdated, setLastUpdated] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  const [watchlistSymbols, setWatchlistSymbols] = useState<Set<string>>(new Set())

  // Persist min market cap in localStorage
  useEffect(() => {
    try { const v = localStorage.getItem('minMcap'); if (v) setMinMcap(Number(v)) } catch {}
  }, [])
  const updateMinMcap = (v: number) => {
    setMinMcap(v)
    try { localStorage.setItem('minMcap', String(v)) } catch {}
  }

  useEffect(() => {
    supabase.from('watchlist').select('symbol').then(({ data }) => {
      setWatchlistSymbols(new Set(data?.map(r => r.symbol) || []))
    })
  }, [])

  const toggleWatchlist = async (symbol: string) => {
    const { data: { user } } = await supabase.auth.getUser()
    if (!user) { supabase.auth.signInWithOAuth({ provider: 'google', options: { redirectTo: window.location.origin } }); return }
    const isIn = watchlistSymbols.has(symbol)
    if (isIn) {
      await supabase.from('watchlist').delete().eq('symbol', symbol).eq('user_id', user.id)
    } else {
      await supabase.from('watchlist').upsert({ symbol, user_id: user.id })
    }
    setWatchlistSymbols(prev => { const next = new Set(prev); isIn ? next.delete(symbol) : next.add(symbol); return next })
  }

  useEffect(() => {
    const load = async () => {
      try {
        const data = await fetchCDN<{ sector: string; data: any }[]>('api/market.json')
          .catch(async (): Promise<{ sector: string; data: any }[]> => {
            const r = await supabase.from('market_cache').select('sector, data').not('sector', 'like', '_sr_%').order('sector')
            return (r.data || []) as any
          })
        if (data) {
          const breadthRow = data.find(r => r.sector === '_breadth')
          if (breadthRow) {
            setBreadth(breadthRow.data as Breadth)
            if ((breadthRow.data as Breadth).date) setLastUpdated((breadthRow.data as Breadth).date!)
          }
          const histRows = data.filter(r => r.sector.startsWith('_breadth_'))
            .map(r => r.data as Breadth).sort((a, b) => (b.date || '').localeCompare(a.date || '')).slice(0, 20)
          setBreadthHistory(histRows)
          const topRsRow = data.find(r => r.sector === '_top_rs')
          if (topRsRow) setTopRS(topRsRow.data as StockRS[])
          const secRS: Record<string, StockRS[]> = {}
          data.filter(r => r.sector.startsWith('_sector_rs_')).forEach(r => {
            secRS[r.sector.replace('_sector_rs_', '')] = r.data as StockRS[]
          })
          setSectorRS(secRS)
          const sectorRows = data.filter(r => !r.sector.startsWith('_')).map(r => r.data as Sector)
          const strengthRows = data.filter(r => r.sector.startsWith('_rs_')).map(r => r.data as StockRS)
          sectorRows.sort((a, b) => b.avg_weekly - a.avg_weekly)
          strengthRows.sort((a, b) => b.rs - a.rs)
          setSectors(sectorRows)
          setWatchlistRS(strengthRows)
        }
      } catch (e) { console.error(e) }
      finally { setLoading(false) }
    }
    load()
  }, [])

  const rsSectors = Object.keys(sectorRS).sort()
  const { prefs } = usePrefs()
  const minMcapRaw = prefs.minMcap * 10_000_000
  const mcapFilter = (s: StockRS) => !prefs.minMcap || !s.mcap || s.mcap >= minMcapRaw
  const filteredRS = (rsFilter === 'watchlist' ? watchlistRS
    : rsFilter === 'all' ? topRS
    : (sectorRS[rsFilter] || [])
  ).filter(mcapFilter).slice(0, rsFilter === 'watchlist' ? 999 : 10)
  // Sort by selected period RS
  filteredRS.sort((a, b) => (b.rs_periods?.[rsPeriod] ?? b.rs) - (a.rs_periods?.[rsPeriod] ?? a.rs))
  const getRS = (s: StockRS) => s.rs_periods?.[rsPeriod] ?? s.rs
  const maxRS = Math.max(...filteredRS.map(s => Math.abs(getRS(s))), 1)
  const filterLabel = rsFilter === 'all' ? 'Top RS' : rsFilter === 'watchlist' ? 'Watchlist' : rsFilter
  const hasSectorRS = rsSectors.length > 0

  const handleFilterClick = (filter: StrengthFilter) => {
    setRsFilter(prev => prev === filter ? 'all' : filter)
    setMobileTab('stocks')
  }

  // CDN data for preview (loaded once)
  const cdnSignals = useRef<Map<string, any[]>>(new Map())
  const cdnPrices = useRef<Map<string, any>>(new Map())
  const cdnFunds = useRef<Map<string, any>>(new Map())
  const cdnSR = useRef<Record<string, any>>({})
  const cdnReady = useRef(false)

  const ensureCDN = async () => {
    if (cdnReady.current) return
    try {
      const [prices, signals, funds, sr] = await Promise.all([
        fetchCDN<any[]>('api/prices.json'),
        fetchCDN<any[]>('api/signals.json'),
        fetchCDN<any[]>('api/fundamentals.json'),
        fetchCDN<Record<string, any>>('api/sr.json'),
      ])
      for (const p of prices) cdnPrices.current.set(p.symbol, p)
      for (const s of signals) {
        const arr = cdnSignals.current.get(s.symbol) || []
        arr.push(s)
        cdnSignals.current.set(s.symbol, arr)
      }
      for (const f of funds) cdnFunds.current.set(f.symbol, f)
      cdnSR.current = sr || {}
      cdnReady.current = true
    } catch {}
  }

  const loadPreview = async (symbol: string) => {
    if (preview?.symbol === symbol) { setPreview(null); return }
    setPreviewLoading(true)
    try {
      await ensureCDN()
      let signals: any[], price: any, fund: any, sr: any[]

      if (cdnReady.current) {
        signals = (cdnSignals.current.get(symbol) || []).sort((a: any, b: any) => (b.confidence ?? 0) - (a.confidence ?? 0))
        price = cdnPrices.current.get(symbol)
        fund = cdnFunds.current.get(symbol)
        sr = cdnSR.current[symbol] || []
      } else {
        const [sigRes, priceRes, fundRes, srRes] = await Promise.all([
          supabase.from('signals').select('*').eq('symbol', symbol).order('confidence', { ascending: false }),
          supabase.from('prices').select('close,prev_close').eq('symbol', symbol).single(),
          supabase.from('fundamentals').select('*').eq('symbol', symbol).single(),
          supabase.from('market_cache').select('data').eq('sector', `_sr_${symbol}`).single(),
        ])
        signals = sigRes.data || []
        price = priceRes.data
        fund = fundRes.data
        sr = srRes.data?.data as any[] || []
      }

      const conf = signals[0]?.confirmations
      setPreview({
        symbol,
        price: price?.close,
        change_pct: price?.close && price?.prev_close ? Math.round((price.close - price.prev_close) / price.prev_close * 1000) / 10 : undefined,
        signals,
        confirmations: conf,
        stage2_weeks: conf?.stage2_weeks,
        stage2_since: conf?.stage2_since,
        fundamentals: fund,
        sr_levels: sr,
      })
    } catch { setPreview(null) }
    finally { setPreviewLoading(false) }
  }

  // Keyboard navigation: ↑↓ to move through stocks
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (filteredRS.length === 0) return
      if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
      e.preventDefault()
      const currentIdx = preview ? filteredRS.findIndex(s => s.symbol === preview.symbol) : -1
      const nextIdx = e.key === 'ArrowDown'
        ? Math.min(currentIdx + 1, filteredRS.length - 1)
        : Math.max(currentIdx - 1, 0)
      loadPreview(filteredRS[nextIdx].symbol)
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  })

  if (loading) return <div className="flex items-center justify-center h-[80vh] text-[var(--text-muted)]">Loading...</div>

  // --- Components ---

  const FilterBtn = ({ filter, label, count, primary }: { filter: StrengthFilter; label: string; count?: number; primary?: boolean }) => {
    const isActive = rsFilter === filter
    return (
      <button onClick={() => handleFilterClick(filter)}
        className={`w-full text-left rounded-xl border p-2.5 transition text-sm ${
          isActive ? 'border-accent/30 bg-accent/5' :
          primary ? 'border-[var(--border)] bg-[var(--surface-light)] card-glow' :
          'border-[var(--border)] bg-[var(--surface)] card-glow'
        }`}>
        <div className="flex items-center gap-2">
          <span className={primary ? 'font-semibold' : 'font-medium'}>{label}</span>
          <div className="flex-1" />
          {count != null && <span className="text-[10px] text-[var(--text-muted)] font-mono">{count}</span>}
        </div>
      </button>
    )
  }

  const navPanel = (
    <div className="space-y-3">
      <div className="space-y-1">
        <FilterBtn filter="all" label="🔥 All" count={topRS.length} primary />
        <FilterBtn filter="watchlist" label="⭐ Watchlist" count={watchlistRS.length} primary />
      </div>

      {hasSectorRS && (
        <div>
          <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-1.5 px-1">Sectors</div>
          <div className="space-y-1">
            {rsSectors.map(sec => (
              <FilterBtn key={sec} filter={sec} label={sec} count={(sectorRS[sec] || []).length} />
            ))}
          </div>
        </div>
      )}

      {sectors.length > 0 && (
        hasSectorRS ? (
          <details className="group">
            <summary className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-1.5 px-1 cursor-pointer list-none flex items-center gap-1">
              Indices <span className="text-[8px] opacity-50 group-open:rotate-90 transition">▶</span>
            </summary>
            <div className="space-y-1 mt-1">{sectors.map((s, i) => <IndexRow key={i} s={s} />)}</div>
          </details>
        ) : (
          <div>
            <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-1.5 px-1">Indices</div>
            <div className="space-y-1">{sectors.map((s, i) => <IndexRow key={i} s={s} />)}</div>
          </div>
        )
      )}

      {lastUpdated && (
        <div className="text-[10px] text-[var(--text-muted)] opacity-40 px-1">Updated {lastUpdated}</div>
      )}
    </div>
  )

  const breadthBar = breadth && (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 mb-4">
      <div className="flex items-center gap-2 mb-3">
        <div className={`w-2 h-2 rounded-full ${breadth.above_200_pct >= 60 ? 'bg-bull' : breadth.above_200_pct >= 40 ? 'bg-yellow-400' : 'bg-bear'}`} />
        <span className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">Breadth</span>
        {breadthHistory.length >= 2 && (() => {
          const weekly = breadthHistory.filter((_, i) => i % 5 === 0).slice(0, 5).reverse()
          if (weekly.length < 2) return null
          const delta = breadth.above_200_pct - weekly[0].above_200_pct
          return delta !== 0 ? <span className={`text-[10px] font-medium ${delta > 0 ? 'text-bull' : 'text-bear'}`}>{delta > 0 ? '↑' : '↓'}{Math.abs(delta).toFixed(1)}</span> : null
        })()}
        <div className="flex-1" />
        <span className="text-bull font-mono text-[10px]">{breadth.new_52w_highs} highs</span>
        <span className="text-bear font-mono text-[10px]">{breadth.new_52w_lows} lows</span>
      </div>
      <div className="flex gap-6">
        <Gauge value={breadth.above_200_pct} label="200 SMA" sub={`${breadth.above_200_sma}/${breadth.total}`} />
        <Gauge value={breadth.above_50_pct} label="50 SMA" sub={`${breadth.above_50_sma}/${breadth.total}`} />
      </div>
    </div>
  )

  const stockList = (
    <div>
      <div className="flex items-center gap-2 mb-3">
        <span className="text-sm font-semibold">{filterLabel}</span>
        <span className="text-[10px] text-[var(--text-muted)]">{filteredRS.length}</span>
        <div className="flex-1" />
        <div className="flex bg-[var(--surface)] rounded-lg p-0.5 border border-[var(--border)]">
          {['1w','1m','3m','6m','1y'].map(p => (
            <button key={p} onClick={() => setRsPeriod(p)}
              className={`px-1.5 py-0.5 rounded-md text-[9px] font-medium transition ${
                rsPeriod === p ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'text-[var(--text-muted)]'
              }`}>{p.toUpperCase()}</button>
          ))}
        </div>
      </div>
      {filteredRS.length === 0 ? (
        <div className="text-center py-16">
          <p className="text-[var(--text-muted)] text-xs mb-1">{rsFilter === 'all' ? 'Data populates after market close' : 'No data for this filter'}</p>
          {rsFilter === 'all' && watchlistRS.length > 0 && (
            <button onClick={() => setRsFilter('watchlist')} className="text-accent text-xs hover:underline">View Watchlist →</button>
          )}
        </div>
      ) : (
        <div className="space-y-1">
          {filteredRS.map((s, i) => {
            const isSelected = preview?.symbol === s.symbol
            return (
              <button key={i} onClick={() => loadPreview(s.symbol)}
                className={`card-glow w-full text-left block rounded-xl border p-3 transition ${
                  isSelected ? 'border-accent/30 bg-accent/5' : 'border-[var(--border)] bg-[var(--surface)] hover:border-accent/20'
                }`}>
                <div className="flex items-center gap-4">
                  <div className="min-w-[70px]">
                    <div className="text-sm font-medium">{s.symbol}</div>
                    {s.sector && <div className="text-[10px] text-[var(--text-muted)] truncate max-w-[70px] opacity-60">{s.sector}</div>}
                  </div>
                  <div className="flex-1" />
                  {(['1w', '1m', '3m'] as const).map(period => {
                    const pct = s.changes[period]
                    return pct != null ? (
                      <div key={period} className="text-right w-[44px]">
                        <div className="text-[8px] text-[var(--text-muted)] uppercase">{period}</div>
                        <div className={`text-[11px] font-mono tabular-nums ${pct >= 0 ? 'text-bull' : 'text-bear'}`}>{pct}%</div>
                      </div>
                    ) : null
                  })}
                  <div className="text-right w-[45px]">
                    <div className="text-[8px] text-[var(--text-muted)]">RS</div>
                    <div className={`text-sm font-mono font-semibold tabular-nums ${getRS(s) >= 0 ? 'text-bull' : 'text-bear'}`}>{getRS(s)}</div>
                  </div>
                </div>
                <div className="mt-2 h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
                  <div className={`h-full rounded-full transition-all duration-500 ${getRS(s) >= 0 ? 'bg-bull/30' : 'bg-bear/30'}`}
                    style={{ width: `${Math.min(Math.abs(getRS(s)) / maxRS * 100, 100)}%` }} />
                </div>
              </button>
            )
          })}
        </div>
      )}
    </div>
  )

  const previewPanel = preview && (
    <div className="space-y-3">
      {/* Header */}
      <div>
        <div className="flex items-center gap-2">
          <span className="text-lg font-semibold">{preview.symbol}</span>
          {preview.stage2_weeks != null && preview.stage2_weeks > 0 && (() => {
            const w = preview.stage2_weeks!
            const color = w <= 4 ? 'bg-bull/20 text-bull' : w <= 16 ? 'bg-accent/20 text-accent' : 'bg-yellow-400/20 text-yellow-400'
            return <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${color}`}>S2 · {w}w</span>
          })()}
          <div className="flex-1" />
          <button onClick={() => toggleWatchlist(preview.symbol)}
            className={`text-sm transition ${watchlistSymbols.has(preview.symbol) ? 'text-yellow-400' : 'text-[var(--text-muted)] opacity-30 hover:opacity-60'}`}>
            {watchlistSymbols.has(preview.symbol) ? '★' : '☆'}
          </button>
        </div>
        {preview.price && (
          <div className="flex items-center gap-2 mt-0.5">
            <span className="font-mono text-sm">₹{preview.price.toLocaleString('en-IN')}</span>
            {preview.change_pct != null && (
              <span className={`font-mono text-xs ${preview.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}>{preview.change_pct}%</span>
            )}
          </div>
        )}
      </div>

      {/* Technicals */}
      {preview.confirmations && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-2">Technicals</div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
            {preview.confirmations.rsi != null && (
              <div className="flex justify-between"><span className="text-[var(--text-muted)]">RSI</span><span className={`font-mono ${preview.confirmations.rsi > 70 ? 'text-bear' : preview.confirmations.rsi < 30 ? 'text-bull' : ''}`}>{preview.confirmations.rsi}</span></div>
            )}
            {preview.confirmations.trend_template_score != null && (
              <div className="flex justify-between"><span className="text-[var(--text-muted)]">Trend</span><span className={`font-mono ${preview.confirmations.trend_template_score >= 6 ? 'text-bull' : ''}`}>{preview.confirmations.trend_template_score}/7</span></div>
            )}
            {preview.confirmations.volume_ratio != null && (
              <div className="flex justify-between"><span className="text-[var(--text-muted)]">Volume</span><span className={`font-mono ${preview.confirmations.volume_ratio > 1.5 ? 'text-bull' : ''}`}>{preview.confirmations.volume_ratio}x avg</span></div>
            )}
            {preview.confirmations.delivery_pct != null && (
              <div className="flex justify-between"><span className="text-[var(--text-muted)]">Delivery</span><span className="font-mono">{preview.confirmations.delivery_pct}%</span></div>
            )}
            {preview.stage2_since && (
              <div className="col-span-2 flex justify-between"><span className="text-[var(--text-muted)]">Stage 2 since</span><span className="font-mono">{preview.stage2_since}</span></div>
            )}
          </div>
        </div>
      )}

      {/* SMA Levels */}
      {preview.confirmations?.sma50 && preview.price && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-2">Moving Averages</div>
          <div className="space-y-1.5 text-xs">
            {[
              { label: '50 SMA', val: preview.confirmations.sma50 },
              { label: '150 SMA', val: preview.confirmations.sma150 },
              { label: '200 SMA', val: preview.confirmations.sma200 },
            ].filter(x => x.val).map(({ label, val }) => (
              <div key={label} className="flex justify-between items-center">
                <span className="text-[var(--text-muted)]">{label}</span>
                <div className="flex items-center gap-2">
                  <span className="font-mono">₹{val.toLocaleString('en-IN')}</span>
                  <span className={`text-[10px] font-mono ${preview.price! > val ? 'text-bull' : 'text-bear'}`}>
                    {((preview.price! - val) / val * 100).toFixed(1)}%
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Support / Resistance */}
      {preview.sr_levels && preview.sr_levels.length > 0 && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-2">Support & Resistance</div>
          <div className="space-y-1 text-xs">
            {preview.sr_levels.slice(0, 6).map((level: any, i: number) => (
              <div key={i} className="flex justify-between">
                <span className={preview.price && level.price > preview.price ? 'text-bear/70' : 'text-bull/70'}>
                  {preview.price && level.price > preview.price ? 'R' : 'S'}
                </span>
                <span className="font-mono">₹{level.price?.toLocaleString('en-IN')}</span>
                {level.strength && <span className="text-[var(--text-muted)] font-mono">{level.strength.toFixed(1)}</span>}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Fundamentals */}
      {preview.fundamentals && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-2">Fundamentals</div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
            {preview.fundamentals.market_cap && (
              <div className="flex justify-between"><span className="text-[var(--text-muted)]">Mkt Cap</span><span className="font-mono">₹{(preview.fundamentals.market_cap / 10000000).toFixed(0)} Cr</span></div>
            )}
            {preview.fundamentals.pe_ratio && (
              <div className="flex justify-between"><span className="text-[var(--text-muted)]">PE</span><span className="font-mono">{preview.fundamentals.pe_ratio}</span></div>
            )}
            {preview.fundamentals.sales_growth_ttm != null && (
              <div className="flex justify-between"><span className="text-[var(--text-muted)]">Sales TTM</span><span className={`font-mono ${preview.fundamentals.sales_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{preview.fundamentals.sales_growth_ttm}%</span></div>
            )}
            {preview.fundamentals.profit_growth_ttm != null && (
              <div className="flex justify-between"><span className="text-[var(--text-muted)]">Profit TTM</span><span className={`font-mono ${preview.fundamentals.profit_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{preview.fundamentals.profit_growth_ttm}%</span></div>
            )}
            {preview.fundamentals.roe_latest != null && (
              <div className="flex justify-between"><span className="text-[var(--text-muted)]">RoE</span><span className="font-mono">{preview.fundamentals.roe_latest}%</span></div>
            )}
            {preview.fundamentals.opm_latest != null && (
              <div className="flex justify-between"><span className="text-[var(--text-muted)]">OPM</span><span className="font-mono">{preview.fundamentals.opm_latest}%</span></div>
            )}
          </div>
        </div>
      )}

      {/* Signals */}
      {preview.signals.length > 0 && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-2">Patterns</div>
          <div className="space-y-1.5">
            {preview.signals.map((sig: any, i: number) => (
              <div key={i} className="flex items-center gap-2 text-xs">
                <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${sig.signal_type === 'BUY' ? 'bg-bull/20 text-bull' : 'bg-bear/20 text-bear'}`}>{sig.signal_type === 'BUY' ? 'Bullish' : 'Bearish'}</span>
                <span className="flex-1">{sig.pattern}</span>
                {sig.drawing?.status && <span className="text-[10px] text-[var(--text-muted)]">{sig.drawing.status.replace(/_/g, ' ').toLowerCase()}</span>}
                {sig.confidence != null && <span className="font-mono text-[var(--text-muted)]">{(sig.confidence * 100).toFixed(0)}%</span>}
              </div>
            ))}
          </div>
        </div>
      )}

      <Link href={`/stock/${preview.symbol}`} className="block text-center text-xs text-accent hover:underline py-1">
        Open full chart →
      </Link>
    </div>
  )

  // --- Layout ---
  return (
    <div className="h-[calc(100vh-48px)] overflow-hidden">
      {/* Desktop: three-panel */}
      <div className="hidden lg:flex h-full">
        <div className="w-[400px] border-r border-[var(--border)] p-4 overflow-y-auto scrollbar-hide">
          <div className="flex items-center gap-3 mb-4">
            
            <h1 className="text-lg font-semibold tracking-tight">Market</h1>
          </div>
          {breadthBar}
          {navPanel}
        </div>
        <div className="flex-1 p-4 overflow-y-auto scrollbar-hide border-r border-[var(--border)]">
          {stockList}
        </div>
        <div className="w-[600px] p-4 overflow-y-auto scrollbar-hide">
          {previewLoading ? (
            <div className="text-center text-[var(--text-muted)] text-xs py-16">Loading...</div>
          ) : preview ? previewPanel : (
            <div className="text-center text-[var(--text-muted)] text-xs py-16 opacity-50">Click a stock to preview</div>
          )}
        </div>
      </div>

      {/* Tablet: two-panel (no preview) */}
      <div className="hidden md:flex lg:hidden h-full">
        <div className="w-[400px] border-r border-[var(--border)] p-4 overflow-y-auto scrollbar-hide">
          <div className="flex items-center gap-3 mb-4">
            
            <h1 className="text-lg font-semibold tracking-tight">Market</h1>
          </div>
          {breadthBar}
          {navPanel}
        </div>
        <div className="flex-1 p-4 overflow-y-auto scrollbar-hide">
          {stockList}
        </div>
      </div>

      {/* Mobile: tabs */}
      <div className="md:hidden h-full flex flex-col">
        <div className="flex items-center gap-3 px-4 pt-4 pb-2">
          
          <h1 className="text-lg font-semibold tracking-tight">Market</h1>
          <div className="flex-1" />
          <div className="flex bg-[var(--surface)] rounded-lg p-0.5 border border-[var(--border)]">
            {(['overview', 'stocks'] as const).map(t => (
              <button key={t} onClick={() => setMobileTab(t)}
                className={`px-3 py-1 rounded-md text-[10px] font-medium transition ${
                  mobileTab === t ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'text-[var(--text-muted)]'
                }`}>
                {t === 'overview' ? 'Overview' : 'Stocks'}
              </button>
            ))}
          </div>
        </div>
        <div className="flex-1 overflow-y-auto scrollbar-hide px-4 pb-4">
          {mobileTab === 'overview' ? <>{breadthBar}{navPanel}</> : stockList}
        </div>
      </div>
    </div>
  )
}
