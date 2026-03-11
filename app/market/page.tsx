'use client'
/**
 * Market page — breadth, sector rotation, relative strength ranking.
 *
 * Sections (all share state — kept in one file intentionally):
 *   - regimePanel   : Market regime + breadth stats + 52W highs/lows
 *   - rotationPanel : Sector rotation chart (weekly RS bars)
 *   - sectorPanel   : Sector performance list with sparklines
 *   - stockList     : RS-ranked stock list with period selector
 */
import { useState, useEffect, useRef } from 'react'
import { supabase } from '../lib/supabase'
import { fetchCDN } from '../lib/cdn'
import { usePrefs } from '../lib/prefs'
import Link from 'next/link'
import FadeIn from '../components/FadeIn'

interface Sector { sector: string; close: number; daily_change: number; pe: number | null; weekly_changes: number[]; avg_weekly: number; momentum?: number }
interface StockRS { symbol: string; price: number; rs: number; rs_periods?: Record<string, number>; stock_change: number; nifty_change: number; changes: Record<string, number>; sector?: string; mcap?: number }
interface Breadth { total: number; above_200_sma: number; above_200_pct: number; above_50_sma: number; above_50_pct: number; above_20_sma?: number; above_20_pct?: number; new_52w_highs: number; new_52w_lows: number; hl_ratio?: number; advancing?: number; declining?: number; date?: string; high_stocks?: { s: string; c: number }[]; low_stocks?: { s: string; c: number }[]; adv_stocks?: { s: string; c: number }[]; dec_stocks?: { s: string; c: number }[] }

const round = (n: number, d: number) => Math.round(n * 10 ** d) / 10 ** d

type RSFilter = 'all' | 'watchlist' | string
type StockListPopup = { title: string; stocks: { s: string; c: number }[] } | null

function regimeLabel(b: Breadth, prevB?: Breadth): { text: string; color: string; detail: string } {
  const hl = b.hl_ratio ?? (b.new_52w_highs / Math.max(b.new_52w_lows, 1))
  const p50 = b.above_50_pct
  const trend = prevB ? p50 - prevB.above_50_pct : 0

  if (hl >= 2 && p50 >= 55)
    return { text: 'STRONG', color: 'text-bull', detail: 'Breakouts likely to follow through' }
  if (hl >= 1 && p50 >= 45)
    return { text: 'HEALTHY', color: 'text-bull/70', detail: 'Selective breakouts working' }
  if (hl >= 0.5 && p50 >= 35)
    return { text: 'MIXED', color: 'text-yellow-400', detail: 'Be selective — not all setups will work' }
  if (trend > 3)
    return { text: 'RECOVERING', color: 'text-bull/70', detail: 'Breadth improving — watch for confirmation' }
  return { text: 'WEAK', color: 'text-bear', detail: 'Breakdowns outnumber breakouts — caution' }
}

function MiniWeeklyBars({ changes }: { changes: number[] }) {
  if (changes.length < 2) return null
  const reversed = [...changes].reverse() // oldest to newest
  const max = Math.max(...reversed.map(Math.abs), 0.1)
  return (
    <div className="flex items-end gap-px h-[14px]">
      {reversed.map((v, i) => (
        <div key={i} className={`w-[3px] rounded-sm ${v >= 0 ? 'bg-bull/60' : 'bg-bear/60'}`}
          style={{ height: `${Math.max(Math.round(Math.abs(v) / max * 100), 15)}%` }} />
      ))}
    </div>
  )
}

function Sparkline({ data, width = 120, height = 28 }: { data: number[]; width?: number; height?: number }) {
  if (data.length < 2) return null
  const min = Math.min(...data), max = Math.max(...data)
  const range = max - min || 1
  const pts = data.map((v, i) => `${(i / (data.length - 1)) * width},${height - ((v - min) / range) * (height - 4) - 2}`).join(' ')
  const last = data[data.length - 1]
  const color = last >= data[0] ? '#22c55e' : '#ef4444'
  return (
    <svg width={width} height={height} className="inline-block">
      <polyline points={pts} fill="none" stroke={color} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function Bar({ value, max, color }: { value: number; max: number; color: string }) {
  const pct = Math.min(Math.abs(value) / Math.max(max, 0.1) * 100, 100)
  return <div className={`h-1.5 rounded-full ${color}`} style={{ width: `${pct}%` }} />
}

export default function Market() {
  const [sectors, setSectors] = useState<Sector[]>([])
  const [topRS, setTopRS] = useState<StockRS[]>([])
  const [watchlistRS, setWatchlistRS] = useState<StockRS[]>([])
  const [sectorRS, setSectorRS] = useState<Record<string, StockRS[]>>({})
  const [indexConstituents, setIndexConstituents] = useState<Record<string, string[]>>({})
  const [breadth, setBreadth] = useState<Breadth | null>(null)
  const [breadthHistory, setBreadthHistory] = useState<Breadth[]>([])
  const [rsFilter, setRsFilter] = useState<RSFilter>('watchlist')
  const [rsPeriod, setRsPeriod] = useState<string>('1m')
  const [lastUpdated, setLastUpdated] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [watchlistSymbols, setWatchlistSymbols] = useState<Set<string>>(new Set())
  const [stockPopup, setStockPopup] = useState<StockListPopup>(null)
  const [leftWidth, setLeftWidth] = useState(500)
  const dragging = useRef(false)
  const { prefs } = usePrefs()

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!dragging.current) return
      const newW = Math.max(280, Math.min(700, e.clientX))
      setLeftWidth(newW)
    }
    const onUp = () => { dragging.current = false; document.body.style.cursor = '' }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
    return () => { window.removeEventListener('mousemove', onMove); window.removeEventListener('mouseup', onUp) }
  }, [])

  useEffect(() => {
    supabase.from('watchlist').select('symbol').then(({ data }) => {
      setWatchlistSymbols(new Set(data?.map(r => r.symbol) || []))
    })
  }, [])

  const [allStocks, setAllStocks] = useState<StockRS[]>([])

  useEffect(() => {
    const load = async () => {
      try {
        // Load prices + fundamentals for full sector filtering
        const [marketData, prices, funds] = await Promise.all([
          fetchCDN<{ sector: string; data: any }[]>('api/market.json')
            .catch(async (): Promise<{ sector: string; data: any }[]> => {
              const r = await supabase.from('market_cache').select('sector, data').not('sector', 'like', '_sr_%').order('sector')
              return (r.data || []) as any
            }),
          fetchCDN<any[]>('api/prices.json').catch(() => []),
          fetchCDN<any[]>('api/fundamentals.json').catch(() => []),
        ])

        // Build all stocks with sector + price for sector filtering
        const fundMap = new Map<string, any>()
        for (const f of funds) fundMap.set(f.symbol, f)
        const stocksWithSector: StockRS[] = []
        for (const p of prices) {
          const f = fundMap.get(p.symbol)
          if (!f?.sector) continue
          const chg = p.prev_close ? round((p.close - p.prev_close) / p.prev_close * 100, 1) : 0
          stocksWithSector.push({ symbol: p.symbol, price: p.close, rs: 0, stock_change: chg, nifty_change: 0, changes: { '1d': chg }, sector: f.sector, mcap: f.market_cap })
        }
        setAllStocks(stocksWithSector)

        const data = marketData
        if (data) {
          const breadthRow = data.find(r => r.sector === '_breadth')
          if (breadthRow) {
            setBreadth(breadthRow.data as Breadth)
            if ((breadthRow.data as Breadth).date) setLastUpdated((breadthRow.data as Breadth).date!)
          }
          const histRows = data.filter(r => r.sector.startsWith('_breadth_'))
            .map(r => r.data as Breadth).sort((a, b) => (a.date || '').localeCompare(b.date || '')).slice(-30)
          setBreadthHistory(histRows)
          const topRsRow = data.find(r => r.sector === '_top_rs')
          if (topRsRow) setTopRS(topRsRow.data as StockRS[])
          const secRS: Record<string, StockRS[]> = {}
          data.filter(r => r.sector.startsWith('_sector_rs_')).forEach(r => {
            secRS[r.sector.replace('_sector_rs_', '')] = r.data as StockRS[]
          })
          setSectorRS(secRS)
          // Index constituents (e.g. _index_Psu Bank → ['SBIN','PNB',...])
          const idxConst: Record<string, string[]> = {}
          data.filter(r => r.sector.startsWith('_index_')).forEach(r => {
            const name = r.sector.replace('_index_', '').toUpperCase()
            idxConst[name] = r.data as string[]
          })
          setIndexConstituents(idxConst)
          const sectorRows = data.filter(r => !r.sector.startsWith('_')).map(r => r.data as Sector)
          const strengthRows = data.filter(r => r.sector.startsWith('_rs_')).map(r => r.data as StockRS)
          sectorRows.sort((a, b) => (b.weekly_changes?.[0] ?? 0) - (a.weekly_changes?.[0] ?? 0))
          strengthRows.sort((a, b) => b.rs - a.rs)
          setSectors(sectorRows)
          setWatchlistRS(strengthRows)
        }
      } catch (e) { console.error(e) }
      finally { setLoading(false) }
    }
    load()
  }, [])

  const minMcapRaw = prefs.minMcap * 10_000_000
  const mcapFilter = (s: StockRS) => !prefs.minMcap || !s.mcap || s.mcap >= minMcapRaw
  // Map Nifty index short names to fundamental sector names
  const INDEX_TO_SECTOR: Record<string, string[]> = {
    'Bank': ['Financial Services'],
    'PSU Bank': ['Financial Services'],
    'Private Bank': ['Financial Services'],
    'Financial Services': ['Financial Services'],
    'IT': ['Information Technology'],
    'Pharma': ['Healthcare'],
    'Healthcare': ['Healthcare'],
    'Metal': ['Metals & Mining'],
    'Auto': ['Automobile and Auto Components'],
    'Energy': ['Oil Gas & Consumable Fuels', 'Power'],
    'Infrastructure': ['Construction', 'Construction Materials', 'Capital Goods'],
    'FMCG': ['Fast Moving Consumer Goods'],
    'Realty': ['Realty'],
    'Consumer Durables': ['Consumer Durables'],
    'Media': ['Media Entertainment & Publication'],
    'Oil & Gas': ['Oil Gas & Consumable Fuels'],
  }

  const filteredRS = (rsFilter === 'watchlist' ? watchlistRS
    : rsFilter === 'all' ? topRS
    : (() => {
        const key = rsFilter.replace(/^Nifty\s+/i, '')
        const mapped = INDEX_TO_SECTOR[key] || INDEX_TO_SECTOR[rsFilter]
        
        // Collect stocks from all sources, deduplicate
        const seen = new Set<string>()
        const result: StockRS[] = []
        const add = (stocks: StockRS[]) => {
          for (const s of stocks) {
            if (!seen.has(s.symbol)) { seen.add(s.symbol); result.push(s) }
          }
        }

        // Index constituents
        const constituents = indexConstituents[key.toUpperCase()]
        if (constituents?.length) {
          const set = new Set(constituents)
          add(allStocks.filter(s => set.has(s.symbol)))
        }
        // Sector RS data
        if ((sectorRS[rsFilter] || []).length > 0) add(sectorRS[rsFilter])
        if ((sectorRS[key] || []).length > 0) add(sectorRS[key])
        if (mapped) add(mapped.flatMap(m => sectorRS[m] || []))
        // All stocks by sector name
        const matcher = (s: StockRS) => mapped ? mapped.some(m => s.sector === m) : s.sector?.toLowerCase().includes(key.toLowerCase())
        add(allStocks.filter(matcher))
        
        return result
      })()
  ).filter(mcapFilter)
  filteredRS.sort((a, b) => {
    const aRS = a.rs_periods?.[rsPeriod] ?? a.rs ?? a.changes?.[rsPeriod] ?? 0
    const bRS = b.rs_periods?.[rsPeriod] ?? b.rs ?? b.changes?.[rsPeriod] ?? 0
    return bRS - aRS
  })
  const displayRS = filteredRS.slice(0, rsFilter === 'watchlist' ? 999 : 50)
  const getRS = (s: StockRS) => s.rs_periods?.[rsPeriod] ?? s.rs ?? s.changes?.[rsPeriod] ?? 0
  const maxRS = Math.max(...displayRS.map(s => Math.abs(getRS(s))), 1)
  const rsSectors = Object.keys(sectorRS).sort()
  const prevBreadth = breadthHistory.length >= 6 ? breadthHistory[breadthHistory.length - 6] : undefined // ~1 week ago
  const nifty = sectors.find(s => s.sector === 'Nifty 50')
  const maxSectorChange = Math.max(...sectors.map(s => Math.abs(s.weekly_changes?.[0] ?? 0)), 0.1)

  if (loading) return <div className="flex items-center justify-center h-[80vh]">
    <div className="w-full max-w-xs px-8 space-y-4">
      <div className="animate-pulse space-y-2">
        <div className="h-4 w-24 bg-[var(--surface-light)] rounded" />
        <div className="h-2 w-full bg-[var(--surface-light)] rounded" />
        <div className="h-2 w-full bg-[var(--surface-light)] rounded" />
        <div className="h-2 w-3/4 bg-[var(--surface-light)] rounded" />
      </div>
    </div>
  </div>

  const regime = breadth ? regimeLabel(breadth, prevBreadth) : null

  // --- Market Regime ---
  const regimePanel = breadth && regime && (
    <FadeIn>
    <div className="space-y-4">
      {/* Hero: Regime + Nifty */}
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
        <div className="flex items-center gap-3 mb-4">
          {nifty && (
            <div>
              <span className="text-label uppercase text-[var(--text-muted)]">Nifty 50</span>
              <div className="flex items-center gap-2">
                <span className="font-mono text-title font-semibold">{nifty.close.toLocaleString('en-IN')}</span>
                <span className={`font-mono text-body ${nifty.daily_change >= 0 ? 'text-bull' : 'text-bear'}`}>{nifty.daily_change >= 0 ? '+' : ''}{nifty.daily_change.toFixed(2)}%</span>
              </div>
            </div>
          )}
          <div className="flex-1" />
          <div className="text-right">
            <div className="text-label text-[var(--text-muted)]">Market Regime</div>
            <div className={`text-title font-bold ${regime.color}`}>{regime.text}</div>
          </div>
        </div>
        <div className="text-body text-[var(--text-muted)] mb-3">{regime.detail}</div>

        {/* Highs vs Lows */}
        <div className="flex items-center gap-3 mb-3">
          <div className="flex-1">
            <div className="flex justify-between text-label mb-1">
              <button onClick={() => breadth.high_stocks?.length ? setStockPopup({ title: '52W Highs', stocks: breadth.high_stocks }) : null}
                className={`text-bull ${breadth.high_stocks?.length ? 'hover:underline cursor-pointer' : ''}`}>{breadth.new_52w_highs} highs</button>
              <button onClick={() => breadth.low_stocks?.length ? setStockPopup({ title: '52W Lows', stocks: breadth.low_stocks }) : null}
                className={`text-bear ${breadth.low_stocks?.length ? 'hover:underline cursor-pointer' : ''}`}>{breadth.new_52w_lows} lows</button>
            </div>
            <div className="h-2 bg-bear/20 rounded-full overflow-hidden flex">
              <div className="h-full bg-bull/70 rounded-full" style={{ width: `${breadth.new_52w_highs / Math.max(breadth.new_52w_highs + breadth.new_52w_lows, 1) * 100}%` }} />
            </div>
          </div>
        </div>

        {/* Advance / Decline */}
        {breadth.advancing != null && (
          <div className="flex items-center gap-3 mb-3">
            <div className="flex-1">
              <div className="flex justify-between text-label mb-1">
                <button onClick={() => breadth.adv_stocks?.length ? setStockPopup({ title: 'Advancing', stocks: breadth.adv_stocks }) : null}
                  className={`text-bull ${breadth.adv_stocks?.length ? 'hover:underline cursor-pointer' : ''}`}>{breadth.advancing} advancing</button>
                <button onClick={() => breadth.dec_stocks?.length ? setStockPopup({ title: 'Declining', stocks: breadth.dec_stocks }) : null}
                  className={`text-bear ${breadth.dec_stocks?.length ? 'hover:underline cursor-pointer' : ''}`}>{breadth.declining} declining</button>
              </div>
              <div className="h-2 bg-bear/20 rounded-full overflow-hidden flex">
                <div className="h-full bg-bull/70 rounded-full" style={{ width: `${breadth.advancing / Math.max(breadth.advancing + (breadth.declining ?? 0), 1) * 100}%` }} />
              </div>
            </div>
          </div>
        )}

        {/* Breadth — stocks above key SMAs (today) */}
        <div className="space-y-1.5">
          <div className="text-label text-[var(--text-muted)]">Stocks above SMA <span className="opacity-50">(today)</span></div>
          {[
            { label: '200d', pct: breadth.above_200_pct, count: breadth.above_200_sma },
            { label: '50d', pct: breadth.above_50_pct, count: breadth.above_50_sma },
            { label: '20d', pct: breadth.above_20_pct ?? 0, count: breadth.above_20_sma ?? 0 },
          ].map(g => (
            <div key={g.label} className="flex items-center gap-2">
              <span className="text-label text-[var(--text-muted)] w-[28px]">{g.label}</span>
              <div className="flex-1 h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
                <div className={`h-full rounded-full ${g.pct >= 55 ? 'bg-bull/70' : g.pct >= 40 ? 'bg-yellow-400/70' : 'bg-bear/70'}`} style={{ width: `${g.pct}%` }} />
              </div>
              <span className="font-mono text-label w-[32px] text-right">{g.pct}%</span>
            </div>
          ))}
        </div>

        {/* Breadth sparkline */}
        {breadthHistory.length >= 5 && (
          <div className="mt-3 pt-3 border-t border-[var(--border)]">
            <div className="flex items-center gap-2">
              <span className="text-label text-[var(--text-muted)]">Breadth trend ({breadthHistory.length}d)</span>
              <div className="flex-1" />
              <Sparkline data={breadthHistory.slice(-30).map(b => b.above_50_pct)} />
            </div>
          </div>
        )}
      </div>

      {lastUpdated && <div className="text-label text-[var(--text-muted)] opacity-40">Updated {lastUpdated}</div>}
    </div>
    </FadeIn>
  )

  // --- Sector Rotation (RRG-inspired) ---
  const niftyWeekly = sectors.find(s => s.sector === 'Nifty 50')?.weekly_changes || []
  const nifty1m = niftyWeekly[2] ?? niftyWeekly[1] ?? 0

  const rotationData = sectors
    .filter(s => s.sector !== 'Nifty 50' && !s.sector.includes('Midcap') && !s.sector.includes('Smallcap') && s.weekly_changes?.length >= 2)
    .map(s => {
      const name = s.sector.replace(/^(Nifty |NIFTY )/, '')
      const perf1m = s.weekly_changes[2] ?? s.weekly_changes[1] ?? 0
      const rs = Math.round((perf1m - nifty1m) * 10) / 10  // relative strength vs Nifty
      const mom = Math.round((s.weekly_changes[0] - (s.weekly_changes[1] ?? 0)) * 10) / 10  // acceleration
      const quadrant = rs >= 0 ? (mom >= 0 ? 'leading' : 'weakening') : (mom >= 0 ? 'improving' : 'lagging')
      return { name, rs, mom, quadrant, change: s.daily_change }
    })

  const QUAD_META: Record<string, { label: string; icon: string; color: string; desc: string }> = {
    leading:    { label: 'Leading',    icon: '🟢', color: 'border-bull/30',    desc: 'Strong & accelerating' },
    improving:  { label: 'Improving',  icon: '🔵', color: 'border-accent/30',  desc: 'Gaining momentum' },
    weakening:  { label: 'Weakening',  icon: '🟡', color: 'border-yellow-400/30', desc: 'Losing steam' },
    lagging:    { label: 'Lagging',    icon: '🔴', color: 'border-bear/30',    desc: 'Weak & slowing' },
  }

  const rotationPanel = rotationData.length > 0 && (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
      <div className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-3">Sector Rotation</div>
      <div className="grid grid-cols-2 gap-2">
        {(['leading', 'weakening', 'improving', 'lagging'] as const).map(q => {
          const meta = QUAD_META[q]
          const items = rotationData.filter(s => s.quadrant === q)
          return (
            <div key={q} className={`rounded-lg border ${meta.color} bg-[var(--surface-light)]/30 p-2.5 min-h-[60px]`}>
              <div className="flex items-center gap-1 mb-1.5">
                <span className="text-xs">{meta.icon}</span>
                <span className="text-label font-semibold">{meta.label}</span>
              </div>
              {items.length > 0 ? (
                <div className="space-y-0.5">
                  {items.map(s => (
                    <button key={s.name} onClick={() => setRsFilter(rsFilter === s.name ? 'watchlist' : s.name)}
                      className="flex items-center gap-1 w-full text-left hover:bg-[var(--surface-light)] rounded px-1 -mx-1 transition">
                      <span className="text-label truncate flex-1">{s.name}</span>
                      <span className={`text-label font-mono ${s.rs >= 0 ? 'text-bull' : 'text-bear'}`}>RS {s.rs >= 0 ? '+' : ''}{s.rs}%</span>
                    </button>
                  ))}
                </div>
              ) : (
                <div className="text-label text-[var(--text-muted)] opacity-40">None</div>
              )}
            </div>
          )
        })}
      </div>
      <div className="text-label text-[var(--text-muted)] opacity-40 mt-2 text-center">RS vs Nifty 50 · 1M window</div>
    </div>
  )

  // --- Sector Momentum ---
  const getSectorChange = (s: Sector): number | null => {
    const c = (s as any).changes as Record<string, number> | undefined
    if (c?.[rsPeriod] != null) return c[rsPeriod]
    // Fallback for old data without changes dict
    if (rsPeriod === '1d') return s.daily_change ?? null
    if (rsPeriod === '1w') return s.weekly_changes?.[0] ?? null
    if (rsPeriod === '1m' && s.weekly_changes?.length >= 4)
      return Math.round(s.weekly_changes.reduce((a, b) => a + b, 0) * 10) / 10
    return null
  }

  const sectorPanel = sectors.length > 0 && (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
      <div className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-3">Sectors</div>
      <div className="space-y-0.5">
        {[...sectors].sort((a, b) => (getSectorChange(b) ?? -999) - (getSectorChange(a) ?? -999)).map((s, i) => {
          const name = s.sector.replace(/^(Nifty |NIFTY )/, '')
          const isNifty50 = s.sector === 'Nifty 50'
          const chg = getSectorChange(s)
          const isActive = !isNifty50 && rsFilter === name
          return (
            <div key={i} className={`flex items-center gap-2 -mx-2 px-2 py-1.5 rounded-lg transition ${
              isNifty50 ? 'border-b border-[var(--border)] mb-1 pb-2' :
              isActive ? 'bg-accent/10 cursor-pointer' : 'hover:bg-[var(--surface-light)] cursor-pointer'
            }`}
              onClick={() => { if (!isNifty50) setRsFilter(isActive ? 'watchlist' : name) }}>
              <span className={`text-body flex-1 truncate ${isNifty50 ? 'font-semibold' : ''}`}>{name}</span>
              {rsPeriod === '1m' && <MiniWeeklyBars changes={s.weekly_changes || []} />}
              {rsPeriod === '1w' && <MiniWeeklyBars changes={(s as any).daily_changes || []} />}
              <span className={`font-mono text-body w-[48px] text-right tabular-nums ${chg != null && chg >= 0 ? 'text-bull' : chg != null ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{chg != null ? `${chg >= 0 ? '+' : ''}${chg}%` : '—'}</span>
            </div>
          )
        })}
      </div>
    </div>
  )

  // --- RS Stock List ---
  const filterLabel = rsFilter === 'all' ? 'Top RS' : rsFilter === 'watchlist' ? 'Watchlist' : rsFilter
  const isSectorFilter = rsFilter !== 'all' && rsFilter !== 'watchlist'
  const stockList = (
    <div>
      <div className="flex items-center gap-2 mb-3 flex-wrap">
        {(['watchlist', 'all'] as RSFilter[]).map(f => (
          <button key={f} onClick={() => setRsFilter(f)}
            className={`px-2.5 py-1 rounded-lg text-body font-medium transition border ${
              rsFilter === f ? 'border-accent/30 bg-accent/10 text-[var(--text)]' : 'border-[var(--border)] text-[var(--text-muted)] hover:text-[var(--text)]'
            }`}>{f === 'watchlist' ? 'Watchlist' : 'All'}</button>
        ))}
        {isSectorFilter && (
          <button onClick={() => setRsFilter('all')}
            className="px-2.5 py-1 rounded-lg text-body font-medium border border-accent/30 bg-accent/10 text-[var(--text)] flex items-center gap-1">
            {rsFilter} <span className="text-[var(--text-muted)] hover:text-[var(--text)]">×</span>
          </button>
        )}
        <div className="flex-1" />
        {/* RS Period — controls sort + highlighted column */}
        <div className="flex items-center gap-1.5">
          <span className="text-label text-[var(--text-muted)]">Sort by</span>
          <div className="flex bg-[var(--surface)] rounded-lg p-0.5 border border-[var(--border)]">
            {['1w','1m','3m','6m','1y'].map(p => (
              <button key={p} onClick={() => setRsPeriod(p)}
                className={`px-2 py-1 rounded-md text-label font-medium transition ${
                  rsPeriod === p ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'text-[var(--text-muted)]'
                }`}>{p.toUpperCase()}</button>
            ))}
          </div>
        </div>
      </div>
      {displayRS.length === 0 ? (
        <div className="text-center py-12 text-[var(--text-muted)] text-body">
          {rsFilter === 'all' ? 'Data populates after next daily scan' : 'No data for this filter'}
        </div>
      ) : (
        <div className="space-y-1">
          {displayRS.map((s, i) => {
            const hasRS = s.rs !== 0 || (s.rs_periods && Object.values(s.rs_periods).some(v => v !== 0))
            const chg1d = s.changes['1d'] ?? (s.price && s.stock_change ? s.stock_change : null)
            return (
            <FadeIn key={i} delay={Math.min(i * 30, 300)}>
            <Link href={`/scan?symbol=${s.symbol}`}
              className="block rounded-xl border border-[var(--border)] bg-[var(--surface)] p-2.5 hover:border-accent/20 transition card-glow">
              <div className="flex items-center gap-3">
                <div className="min-w-[70px]">
                  <div className="text-body font-medium">{s.symbol}</div>
                  {s.sector && <div className="text-label text-[var(--text-muted)] truncate max-w-[80px] opacity-50">{s.sector}</div>}
                </div>
                <div className="flex-1" />
                {hasRS ? (
                  <div className="flex items-center gap-3 flex-shrink-0">
                    {/* Price */}
                    <div className="w-16 text-right">
                      <div className="text-label text-[var(--text-muted)]">Price</div>
                      <div className="text-body font-mono tabular-nums">₹{s.price.toLocaleString('en-IN')}</div>
                    </div>
                    {/* Period change */}
                    <div className="w-14 text-right">
                      {(() => {
                        const pct = s.changes[rsPeriod as '1w'|'1m'|'3m'|'6m'|'1y'] ?? null
                        return pct != null ? <>
                          <div className="text-label text-accent uppercase">{rsPeriod}</div>
                          <div className={`text-body font-mono tabular-nums ${pct >= 0 ? 'text-bull' : 'text-bear'}`}>{pct >= 0 ? '+' : ''}{pct}%</div>
                        </> : <div className="text-label text-[var(--text-muted)]">—</div>
                      })()}
                    </div>
                    {/* RS score */}
                    <div className="w-12 text-right">
                      <div className="text-label text-[var(--text-muted)]">RS</div>
                      <div className={`text-body font-mono font-bold tabular-nums ${getRS(s) >= 0 ? 'text-bull' : 'text-bear'}`}>{getRS(s)}</div>
                    </div>
                  </div>
                ) : (
                  <>
                    {s.price > 0 && <span className="font-mono text-body">₹{s.price.toLocaleString('en-IN')}</span>}
                    {chg1d != null && <span className={`font-mono text-body ${chg1d >= 0 ? 'text-bull' : 'text-bear'}`}>{chg1d >= 0 ? '+' : ''}{chg1d}%</span>}
                  </>
                )}
              </div>
            </Link>
            </FadeIn>
          )})}
        </div>
      )}
    </div>
  )

  return (
    <div className="h-[calc(100vh-48px)] overflow-hidden relative">
      {/* Stock list popup */}
      {stockPopup && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 backdrop-blur-sm" onClick={() => setStockPopup(null)}>
          <div className="bg-[var(--surface)] border border-[var(--border)] rounded-2xl shadow-2xl w-[340px] max-h-[70vh] flex flex-col" onClick={e => e.stopPropagation()}>
            <div className="flex items-center gap-2 px-4 py-3 border-b border-[var(--border)]">
              <span className="text-title font-semibold">{stockPopup.title}</span>
              <span className="text-label text-[var(--text-muted)]">{stockPopup.stocks.length}</span>
              <div className="flex-1" />
              <button onClick={() => setStockPopup(null)} className="text-[var(--text-muted)] hover:text-[var(--text)]">✕</button>
            </div>
            <div className="overflow-y-auto scrollbar-hide p-2">
              {stockPopup.stocks.map((st, i) => (
                <Link key={i} href={`/scan?symbol=${st.s}`} className="flex items-center gap-2 px-2 py-1.5 rounded-lg hover:bg-[var(--surface-light)] transition">
                  <span className="text-body font-medium flex-1">{st.s}</span>
                  <span className={`font-mono text-body ${st.c >= 0 ? 'text-bull' : 'text-bear'}`}>{st.c >= 0 ? '+' : ''}{st.c}%</span>
                </Link>
              ))}
            </div>
          </div>
        </div>
      )}
      {/* Desktop */}
      <div className="hidden md:flex h-full">
        <div className="flex-shrink-0 border-r border-[var(--border)] p-4 overflow-y-auto scrollbar-hide space-y-4"
          style={{ width: leftWidth }}>
          {regimePanel}
          {rotationPanel}

          {sectorPanel}
        </div>
        {/* Drag handle */}
        <div
          onMouseDown={() => { dragging.current = true; document.body.style.cursor = 'col-resize' }}
          className="w-1 flex-shrink-0 cursor-col-resize hover:bg-accent/40 active:bg-accent/60 transition-colors relative group"
          style={{ background: 'var(--border)' }}>
          {/* Visible grip dots */}
          <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 flex flex-col gap-1 opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none">
            {[0,1,2].map(i => <div key={i} className="w-1 h-1 rounded-full bg-accent/60" />)}
          </div>
        </div>
        <div className="flex-1 min-w-0 p-4 overflow-y-auto scrollbar-hide">
          <div className="max-w-3xl mx-auto">
            {stockList}
          </div>
        </div>
      </div>
      {/* Mobile */}
      <div className="md:hidden h-full overflow-y-auto scrollbar-hide p-4 space-y-4">
        {regimePanel}
        {rotationPanel}
        {sectorPanel}
        {stockList}
      </div>
    </div>
  )
}
