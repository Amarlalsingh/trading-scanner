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
import { useState, useEffect } from 'react'
import { supabase } from '../lib/supabase'
import { fetchCDN } from '../lib/cdn'
import { usePrefs } from '../lib/prefs'
import Link from 'next/link'

interface Sector { sector: string; close: number; daily_change: number; pe: number | null; weekly_changes: number[]; avg_weekly: number; momentum?: number }
interface StockRS { symbol: string; price: number; rs: number; rs_periods?: Record<string, number>; stock_change: number; nifty_change: number; changes: Record<string, number>; sector?: string; mcap?: number }
interface Breadth { total: number; above_200_sma: number; above_200_pct: number; above_50_sma: number; above_50_pct: number; above_20_sma?: number; above_20_pct?: number; new_52w_highs: number; new_52w_lows: number; hl_ratio?: number; advancing?: number; declining?: number; date?: string; high_stocks?: { s: string; c: number }[]; low_stocks?: { s: string; c: number }[]; adv_stocks?: { s: string; c: number }[]; dec_stocks?: { s: string; c: number }[]; mcap_breadth?: Record<string, { total: number; above_50_pct: number; above_200_pct: number }> }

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

function Sparkline({ data, width = 200, height = 32, dates }: { data: number[]; width?: number; height?: number; dates?: string[] }) {
  const [hover, setHover] = useState<number | null>(null)
  if (data.length < 2) return null
  const min = Math.min(...data), max = Math.max(...data)
  const range = max - min || 1
  const pad = 2
  const xStep = (width - pad * 2) / (data.length - 1)
  const yScale = (v: number) => height - pad - ((v - min) / range) * (height - pad * 2)
  const pts = data.map((v, i) => `${pad + i * xStep},${yScale(v)}`).join(' ')
  const last = data[data.length - 1]
  const color = last >= data[0] ? '#22c55e' : '#ef4444'

  const handleMouse = (e: React.MouseEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    const x = e.clientX - rect.left
    const idx = Math.round((x - pad) / xStep)
    setHover(Math.max(0, Math.min(data.length - 1, idx)))
  }

  return (
    <div style={{ width }} className="relative">
      <svg width={width} height={height} className="block" onMouseMove={handleMouse} onMouseLeave={() => setHover(null)}>
        {/* Y-axis min/max */}
        <text x={width - 1} y={8} textAnchor="end" fontSize={7} fill="var(--text-muted)" opacity={0.4}>{max.toFixed(0)}%</text>
        <text x={width - 1} y={height - 1} textAnchor="end" fontSize={7} fill="var(--text-muted)" opacity={0.4}>{min.toFixed(0)}%</text>
        <polyline points={pts} fill="none" stroke={color} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        {hover !== null && (
          <>
            <circle cx={pad + hover * xStep} cy={yScale(data[hover])} r={3} fill={color} stroke="var(--surface)" strokeWidth={1.5} />
            <line x1={pad + hover * xStep} y1={0} x2={pad + hover * xStep} y2={height} stroke={color} strokeWidth={0.5} opacity={0.3} />
          </>
        )}
      </svg>
      {hover !== null && (
        <div className="absolute -top-6 px-1.5 py-0.5 rounded bg-[var(--surface-light)] border border-[var(--border)] text-[9px] font-mono whitespace-nowrap pointer-events-none shadow-sm"
          style={{ left: Math.min(Math.max(0, pad + hover * xStep - 30), width - 60) }}>
          {dates?.[hover] ? `${dates[hover]}: ` : ''}{data[hover].toFixed(1)}%
        </div>
      )}
    </div>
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
  const [fiiDii, setFiiDii] = useState<any[]>([])
  const [rsFilter, setRsFilter] = useState<RSFilter>('watchlist')
  const [rsPeriod, setRsPeriod] = useState<string>('1m')
  const [lastUpdated, setLastUpdated] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [watchlistSymbols, setWatchlistSymbols] = useState<Set<string>>(new Set())
  const [stockPopup, setStockPopup] = useState<StockListPopup>(null)
  const [rotationView, setRotationView] = useState<'grid' | 'chart'>('grid')
  const { prefs } = usePrefs()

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
          const fiiRow = data.find(r => r.sector === '_fii_dii')
          if (fiiRow) setFiiDii(fiiRow.data as any[])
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
  const [showAll, setShowAll] = useState(false)
  const displayRS = filteredRS.slice(0, rsFilter === 'watchlist' || showAll ? 999 : 50)
  const getRS = (s: StockRS) => s.rs_periods?.[rsPeriod] ?? s.rs ?? s.changes?.[rsPeriod] ?? 0
  const maxRS = Math.max(...displayRS.map(s => Math.abs(getRS(s))), 1)
  const rsSectors = Object.keys(sectorRS).sort()
  const prevBreadth = breadthHistory.length >= 6 ? breadthHistory[breadthHistory.length - 6] : undefined // ~1 week ago
  const nifty = sectors.find(s => s.sector === 'Nifty 50')
  const maxSectorChange = Math.max(...sectors.map(s => Math.abs(s.weekly_changes?.[0] ?? 0)), 0.1)

  if (loading) return <div className="h-[80vh] max-w-5xl mx-auto p-4 space-y-4">
    {/* Skeleton: regime + rotation */}
    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
      {[0, 1].map(i => (
        <div key={i} className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 animate-pulse">
          <div className="h-5 w-32 bg-[var(--surface-light)] rounded mb-3" />
          <div className="space-y-2">
            <div className="h-3 w-full bg-[var(--surface-light)] rounded" />
            <div className="h-3 w-3/4 bg-[var(--surface-light)] rounded" />
            <div className="h-3 w-5/6 bg-[var(--surface-light)] rounded" />
          </div>
          <div className="h-24 w-full bg-[var(--surface-light)] rounded mt-3" />
        </div>
      ))}
    </div>
    {/* Skeleton: FII/DII + heatmap */}
    <div className="grid grid-cols-1 md:grid-cols-[1fr_2fr] gap-4">
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 animate-pulse">
        <div className="h-4 w-24 bg-[var(--surface-light)] rounded mb-3" />
        <div className="grid grid-cols-3 gap-3">{[0,1,2].map(i => <div key={i} className="h-12 bg-[var(--surface-light)] rounded" />)}</div>
      </div>
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 animate-pulse">
        <div className="h-4 w-28 bg-[var(--surface-light)] rounded mb-3" />
        <div className="grid grid-cols-4 gap-1">{Array.from({length: 12}).map((_, i) => <div key={i} className="aspect-[4/3] bg-[var(--surface-light)] rounded" />)}</div>
      </div>
    </div>
    {/* Skeleton: stock list */}
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 animate-pulse space-y-2">
      <div className="h-4 w-20 bg-[var(--surface-light)] rounded" />
      {[0,1,2,3,4].map(i => <div key={i} className="h-8 w-full bg-[var(--surface-light)] rounded" />)}
    </div>
  </div>

  const regime = breadth ? regimeLabel(breadth, prevBreadth) : null

  // --- Market Regime ---
  const regimePanel = breadth && regime ? (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 h-full">
      <div className="flex items-center gap-3 mb-3">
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
          <div className="text-label text-[var(--text-muted)]">Regime</div>
          <div className={`text-title font-bold ${regime.color}`}>{regime.text}</div>
        </div>
      </div>
      <div className="text-label text-[var(--text-muted)] mb-3">{regime.detail}</div>

      {/* Highs vs Lows */}
      <div className="mb-2">
        <div className="flex justify-between text-label mb-1">
          <button onClick={() => breadth.high_stocks?.length ? setStockPopup({ title: '52W Highs', stocks: breadth.high_stocks }) : null}
            className={`text-bull ${breadth.high_stocks?.length ? 'hover:underline cursor-pointer' : ''}`}>{breadth.new_52w_highs} highs</button>
          <button onClick={() => breadth.low_stocks?.length ? setStockPopup({ title: '52W Lows', stocks: breadth.low_stocks }) : null}
            className={`text-bear ${breadth.low_stocks?.length ? 'hover:underline cursor-pointer' : ''}`}>{breadth.new_52w_lows} lows</button>
        </div>
        <div className="h-1.5 bg-bear/20 rounded-full overflow-hidden flex">
          <div className="h-full bg-bull/70 rounded-full" style={{ width: `${breadth.new_52w_highs / Math.max(breadth.new_52w_highs + breadth.new_52w_lows, 1) * 100}%` }} />
        </div>
      </div>

      {/* Advance / Decline */}
      {breadth.advancing != null && (
        <div className="mb-2">
          <div className="flex justify-between text-label mb-1">
            <button onClick={() => breadth.adv_stocks?.length ? setStockPopup({ title: 'Advancing', stocks: breadth.adv_stocks }) : null}
              className={`text-bull ${breadth.adv_stocks?.length ? 'hover:underline cursor-pointer' : ''}`}>{breadth.advancing} advancing</button>
            <button onClick={() => breadth.dec_stocks?.length ? setStockPopup({ title: 'Declining', stocks: breadth.dec_stocks }) : null}
              className={`text-bear ${breadth.dec_stocks?.length ? 'hover:underline cursor-pointer' : ''}`}>{breadth.declining} declining</button>
          </div>
          <div className="h-1.5 bg-bear/20 rounded-full overflow-hidden flex">
            <div className="h-full bg-bull/70 rounded-full" style={{ width: `${breadth.advancing / Math.max(breadth.advancing + (breadth.declining ?? 0), 1) * 100}%` }} />
          </div>
        </div>
      )}

      {/* SMA breadth bars */}
      <div className="space-y-1">
        {[
          { label: '200d', pct: breadth.above_200_pct },
          { label: '50d', pct: breadth.above_50_pct },
          { label: '20d', pct: breadth.above_20_pct ?? 0 },
        ].map(g => (
          <div key={g.label} className="flex items-center gap-2">
            <span className="text-label text-[var(--text-muted)] w-[28px]">{g.label}</span>
            <div className="flex-1 h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
              <div className={`h-full rounded-full ${g.pct >= 55 ? 'bg-bull/70' : g.pct >= 40 ? 'bg-yellow-400/70' : 'bg-bear/70'}`} style={{ width: `${g.pct}%` }} />
            </div>
            <span className="font-mono text-label w-[28px] text-right">{g.pct}%</span>
          </div>
        ))}
      </div>

      {/* Breadth trend */}
      {breadthHistory.length >= 5 && (() => {
        const periodDays: Record<string, number> = { '1w': 7, '1m': 30, '3m': 90, '6m': 180, '1y': 365 }
        const days = periodDays[rsPeriod] || 30
        const trendData = breadthHistory.slice(-days)
        const first = trendData[0]
        const last = trendData[trendData.length - 1]
        const firstDate = first?.date ? new Date(first.date).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }) : ''
        const lastDate = last?.date ? new Date(last.date).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }) : ''
        const trendDates = trendData.map(b => b.date ? new Date(b.date).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }) : '')
        return (
          <div className="mt-2 pt-2 border-t border-[var(--border)]/50">
            <div className="flex items-center justify-between mb-1">
              <span className="text-label text-[var(--text-muted)]">Stocks above 50 DMA — {rsPeriod.toUpperCase()} trend</span>
              <span className="text-label font-mono text-[var(--text-muted)]">{last?.above_50_pct}%</span>
            </div>
            <Sparkline data={trendData.map(b => b.above_50_pct)} width={200} dates={trendDates} />
            <div className="flex justify-between text-[9px] text-[var(--text-muted)] opacity-50 mt-0.5" style={{ width: 200 }}>
              <span>{firstDate}</span>
              <span>{lastDate}</span>
            </div>
          </div>
        )
      })()}
      {lastUpdated && (
        <div className="text-[9px] text-[var(--text-muted)] opacity-40 mt-2 text-right">
          Updated {new Date(lastUpdated).toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })}
        </div>
      )}
    </div>
  ) : null;
  const niftyWeekly = sectors.find(s => s.sector === 'Nifty 50')?.weekly_changes || []
  const niftyChanges = ((sectors.find(s => s.sector === 'Nifty 50') as any)?.changes || {})

  // Use period-appropriate data for rotation
  const getNiftyPerf = () => {
    if (niftyChanges[rsPeriod] != null) return niftyChanges[rsPeriod]
    if (rsPeriod === '1w') return niftyWeekly[0] ?? 0
    if (rsPeriod === '1m') return niftyWeekly[2] ?? niftyWeekly[1] ?? 0
    if (rsPeriod === '3m') return niftyWeekly.slice(0, 12).reduce((a, b) => a + b, 0)
    return niftyWeekly[2] ?? 0
  }
  const niftyPerf = getNiftyPerf()

  const rotationData = sectors
    .filter(s => s.sector !== 'Nifty 50' && !s.sector.includes('Midcap') && !s.sector.includes('Smallcap') && s.weekly_changes?.length >= 2)
    .map(s => {
      const name = s.sector.replace(/^(Nifty |NIFTY )/, '')
      const sChanges = ((s as any).changes || {})
      const perf = sChanges[rsPeriod] ?? (rsPeriod === '1w' ? s.weekly_changes[0] : rsPeriod === '1m' ? (s.weekly_changes[2] ?? s.weekly_changes[1] ?? 0) : s.weekly_changes[2] ?? 0)
      const rs = Math.round((perf - niftyPerf) * 10) / 10
      const prevPerf = sChanges[rsPeriod === '1w' ? '1d' : rsPeriod === '1m' ? '1w' : '1m'] ?? (s.weekly_changes[1] ?? 0)
      const prevNifty = niftyChanges[rsPeriod === '1w' ? '1d' : rsPeriod === '1m' ? '1w' : '1m'] ?? (niftyWeekly[1] ?? 0)
      const prevRS = Math.round((prevPerf - prevNifty) * 10) / 10
      const mom = Math.round((rs - prevRS) * 10) / 10
      const quadrant = rs >= 0 ? (mom >= 0 ? 'leading' : 'weakening') : (mom >= 0 ? 'improving' : 'lagging')
      return { name, rs, mom, quadrant, change: s.daily_change }
    })

  const QUAD_META = {
    leading:    { label: 'Leading',    icon: '🟢', color: 'border-bull/30',    desc: 'Strong & accelerating' },
    improving:  { label: 'Improving',  icon: '🔵', color: 'border-accent/30',  desc: 'Gaining momentum' },
    weakening:  { label: 'Weakening',  icon: '🟡', color: 'border-yellow-400/30', desc: 'Losing steam' },
    lagging:    { label: 'Lagging',    icon: '🔴', color: 'border-bear/30',    desc: 'Weak & slowing' },
  }

  const rotationPanel = rotationData.length > 0 ? (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 h-full flex flex-col">
      <div className="flex items-center mb-3">
        <span className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)]">Sector Rotation</span>
        <div className="flex-1" />
        <div className="flex bg-[var(--surface-light)] rounded-lg p-0.5 border border-[var(--border)]">
          {(['grid', 'chart'] as const).map(v => (
            <button key={v} onClick={() => setRotationView(v)}
              className={`px-2 py-0.5 rounded-md text-[10px] font-medium transition ${rotationView === v ? 'bg-[var(--surface)] text-[var(--text)] shadow-sm' : 'text-[var(--text-muted)]'}`}>
              {v === 'grid' ? '▦ Grid' : '◉ Chart'}
            </button>
          ))}
        </div>
      </div>

      {rotationView === 'grid' ? (
        /* ── Quadrant Grid (default) ── */
        <div className="grid grid-cols-2 gap-2 flex-1">
          {(['leading', 'weakening', 'improving', 'lagging'] as const).map(q => {
            const meta = QUAD_META[q]
            const items = rotationData.filter(s => s.quadrant === q)
            return (
              <div key={q} className={`rounded-lg border ${meta.color} bg-[var(--surface-light)]/30 p-2 min-h-[50px]`}>
                <div className="flex items-center gap-1 mb-1">
                  <span className="text-[10px]">{meta.icon}</span>
                  <span className="text-label font-semibold">{meta.label}</span>
                </div>
                {items.length > 0 ? (
                  <div className="space-y-0.5">
                    {items.map(s => {
                      const sectorData = sectors.find(sec => sec.sector.replace(/^(Nifty |NIFTY )/, '') === s.name)
                      return (
                        <button key={s.name} onClick={() => setRsFilter(rsFilter === s.name ? 'watchlist' : s.name)}
                          className={`flex items-center gap-1 w-full text-left hover:bg-[var(--surface-light)] rounded px-1 -mx-1 transition ${rsFilter === s.name ? 'bg-accent/10' : ''}`}>
                          <span className="text-label truncate w-[80px] flex-shrink-0">{s.name}</span>
                          <span className="w-[40px] flex-shrink-0">{sectorData && <MiniWeeklyBars changes={sectorData.weekly_changes || []} />}</span>
                          <span className={`text-label font-mono w-[42px] text-right flex-shrink-0 ${s.rs >= 0 ? 'text-bull' : 'text-bear'}`}>{s.rs >= 0 ? '+' : ''}{s.rs}%</span>
                        </button>
                      )
                    })}
                  </div>
                ) : (
                  <div className="text-label text-[var(--text-muted)] opacity-40">None</div>
                )}
              </div>
            )
          })}
        </div>
      ) : (
        /* ── RRG Scatter Plot ── */
        (() => {
          const W = 320, H = 260, PAD = 36, PADT = 12
          const plotW = W - PAD * 2, plotH = H - PAD - PADT
          const maxAbs = Math.max(...rotationData.map(d => Math.max(Math.abs(d.rs), Math.abs(d.mom))), 1)
          const range = Math.ceil(maxAbs) + 1
          const scaleX = (v: number) => PAD + (v + range) / (range * 2) * plotW
          const scaleY = (v: number) => PADT + (range - v) / (range * 2) * plotH
          const cx = scaleX(0), cy = scaleY(0)

          const quadColors = [
            { x: PAD, y: PADT, w: cx - PAD, h: cy - PADT, fill: 'rgba(59,130,246,0.06)' },
            { x: cx, y: PADT, w: PAD + plotW - cx, h: cy - PADT, fill: 'rgba(34,197,94,0.06)' },
            { x: PAD, y: cy, w: cx - PAD, h: PADT + plotH - cy, fill: 'rgba(239,68,68,0.06)' },
            { x: cx, y: cy, w: PAD + plotW - cx, h: PADT + plotH - cy, fill: 'rgba(234,179,8,0.06)' },
          ]
          const quadLabels: { text: string; x: number; y: number; anchor: 'start' | 'end'; color: string }[] = [
            { text: 'Improving', x: PAD + 4, y: PADT + 12, anchor: 'start', color: 'rgba(59,130,246,0.35)' },
            { text: 'Leading', x: PAD + plotW - 4, y: PADT + 12, anchor: 'end', color: 'rgba(34,197,94,0.35)' },
            { text: 'Lagging', x: PAD + 4, y: PADT + plotH - 4, anchor: 'start', color: 'rgba(239,68,68,0.35)' },
            { text: 'Weakening', x: PAD + plotW - 4, y: PADT + plotH - 4, anchor: 'end', color: 'rgba(234,179,8,0.35)' },
          ]

          // Sparse ticks to avoid clutter
          const tickStep = range > 5 ? 2 : 1
          const ticks: number[] = []
          for (let i = -range; i <= range; i += tickStep) if (i !== 0) ticks.push(i)

          // Label collision avoidance: greedy placement
          const sorted = [...rotationData].sort((a, b) => Math.abs(b.rs) + Math.abs(b.mom) - Math.abs(a.rs) - Math.abs(a.mom)) // prominent sectors first
          const placed: { x: number; y: number }[] = []
          const labelOffsets: Record<string, { dx: number; dy: number }> = {}
          const OFFSETS = [
            { dx: 0, dy: -9 },   // above
            { dx: 0, dy: 13 },   // below
            { dx: 20, dy: 2 },   // right
            { dx: -20, dy: 2 },  // left
            { dx: 15, dy: -9 },  // top-right
            { dx: -15, dy: -9 }, // top-left
            { dx: 15, dy: 13 },  // bottom-right
            { dx: -15, dy: 13 }, // bottom-left
          ]
          for (const d of sorted) {
            const px = scaleX(d.rs), py = scaleY(d.mom)
            let best = OFFSETS[0]
            for (const off of OFFSETS) {
              const lx = px + off.dx, ly = py + off.dy
              const collides = placed.some(p => Math.abs(lx - p.x) < 32 && Math.abs(ly - p.y) < 10)
              if (!collides) { best = off; break }
            }
            placed.push({ x: px + best.dx, y: py + best.dy })
            labelOffsets[d.name] = best
          }

          return (
            <div className="flex-1 flex flex-col">
              <svg viewBox={`0 0 ${W} ${H}`} className="w-full flex-1" style={{ minHeight: 220 }}>
                {quadColors.map((q, i) => <rect key={i} x={q.x} y={q.y} width={q.w} height={q.h} fill={q.fill} />)}

                {/* Grid */}
                {ticks.map(t => (
                  <g key={t} opacity={0.12}>
                    <line x1={scaleX(t)} y1={PADT} x2={scaleX(t)} y2={PADT + plotH} stroke="var(--text-muted)" strokeWidth={0.5} strokeDasharray="2,3" />
                    <line x1={PAD} y1={scaleY(t)} x2={PAD + plotW} y2={scaleY(t)} stroke="var(--text-muted)" strokeWidth={0.5} strokeDasharray="2,3" />
                  </g>
                ))}

                {/* Axes */}
                <line x1={PAD} y1={cy} x2={PAD + plotW} y2={cy} stroke="var(--text-muted)" strokeWidth={0.75} opacity={0.4} />
                <line x1={cx} y1={PADT} x2={cx} y2={PADT + plotH} stroke="var(--text-muted)" strokeWidth={0.75} opacity={0.4} />
                <text x={PAD + plotW} y={cy - 5} textAnchor="end" fontSize={9} fill="var(--text-muted)" opacity={0.5}>RS →</text>
                <text x={cx + 5} y={PADT + 10} fontSize={9} fill="var(--text-muted)" opacity={0.5}>Momentum ↑</text>

                {/* Tick labels */}
                {ticks.map(t => (
                  <g key={`t${t}`}>
                    <text x={scaleX(t)} y={PADT + plotH + 12} textAnchor="middle" fontSize={8} fill="var(--text-muted)" opacity={0.4}>{t > 0 ? `+${t}` : t}</text>
                    <text x={PAD - 5} y={scaleY(t) + 3} textAnchor="end" fontSize={8} fill="var(--text-muted)" opacity={0.4}>{t > 0 ? `+${t}` : t}</text>
                  </g>
                ))}

                {/* Quadrant labels */}
                {quadLabels.map((l, i) => (
                  <text key={i} x={l.x} y={l.y} textAnchor={l.anchor} fontSize={9} fontWeight={600} fill={l.color}>{l.text}</text>
                ))}

                {/* Data points */}
                {rotationData.map(d => {
                  const x = scaleX(d.rs), y = scaleY(d.mom)
                  const dotColor = d.quadrant === 'leading' ? '#22c55e' : d.quadrant === 'improving' ? '#3b82f6' : d.quadrant === 'weakening' ? '#eab308' : '#ef4444'
                  const isSelected = rsFilter === d.name
                  const ly = labelOffsets[d.name] ?? { dx: 0, dy: -8 }
                  return (
                    <g key={d.name} className="cursor-pointer" onClick={() => setRsFilter(rsFilter === d.name ? 'watchlist' : d.name)}>
                      {isSelected && <circle cx={x} cy={y} r={10} fill={dotColor} opacity={0.15} />}
                      <circle cx={x} cy={y} r={isSelected ? 5 : 4} fill={dotColor} opacity={0.9} stroke={isSelected ? 'var(--text)' : 'none'} strokeWidth={1} />
                      <text x={x + ly.dx} y={y + ly.dy} textAnchor="middle" fontSize={8.5} fontWeight={isSelected ? 700 : 500}
                        fill={isSelected ? 'var(--text)' : 'var(--text-muted)'}>
                        {d.name.length > 12 ? d.name.slice(0, 11) + '…' : d.name}
                      </text>
                      <title>{`${d.name}\nRS: ${d.rs >= 0 ? '+' : ''}${d.rs}%\nMomentum: ${d.mom >= 0 ? '+' : ''}${d.mom}\nToday: ${d.change >= 0 ? '+' : ''}${d.change.toFixed(1)}%`}</title>
                    </g>
                  )
                })}
              </svg>
            </div>
          )
        })()
      )}

      <div className="text-label text-[var(--text-muted)] opacity-40 mt-2 text-center">Relative Strength vs Nifty 50 · {rsPeriod.toUpperCase()} window</div>
    </div>
  ) : null;

  // --- RS Stock List ---
  const filterLabel = rsFilter === 'all' ? 'Top RS' : rsFilter === 'watchlist' ? 'Watchlist' : rsFilter;
  const isSectorFilter = rsFilter !== 'all' && rsFilter !== 'watchlist';

  function renderStockList() {
    return (
      <div>
        <div className="flex items-center gap-2 mb-3 flex-wrap">
          {['watchlist', 'all'].map(f => (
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
          <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] divide-y divide-[var(--border)]/30">
            {displayRS.map((s, i) => {
              const hasRS = s.rs !== 0 || (s.rs_periods && Object.values(s.rs_periods).some(v => v !== 0))
              const chg1d = s.changes?.['1d'] ?? (s.price && s.stock_change ? s.stock_change : null)
              const pct = s.changes?.[rsPeriod] ?? chg1d
              const rsVal = getRS(s)
              return (
                <Link key={i} href={`/scan?symbol=${s.symbol}`}
                  className="flex items-center gap-3 px-3 py-2.5 hover:bg-[var(--surface-light)]/50 transition">
                  <div className="min-w-[80px]">
                    <div className="text-body font-medium">{s.symbol}</div>
                    {s.sector && <div className="text-label text-[var(--text-muted)] truncate max-w-[90px] opacity-50">{s.sector}</div>}
                  </div>
                  <div className="flex-1" />
                  <div className="w-16 text-right">
                    {pct != null ? (
                      <div>
                        <div className="text-[9px] text-[var(--text-muted)] uppercase">{rsPeriod}</div>
                        <div className={`text-body font-mono tabular-nums ${pct >= 0 ? 'text-bull' : 'text-bear'}`}>{pct >= 0 ? '+' : ''}{pct}%</div>
                      </div>
                    ) : <div className="text-[var(--text-muted)]">—</div>}
                  </div>
                  <div className="w-12 text-right">
                    {rsVal !== 0 || hasRS ? (
                      <div>
                        <div className="text-[9px] text-[var(--text-muted)]" title="Relative Strength vs Nifty 50">RS</div>
                        <div className={`text-body font-mono font-bold tabular-nums ${rsVal >= 0 ? 'text-bull' : 'text-bear'}`}>{rsVal}</div>
                      </div>
                    ) : <div className="text-[var(--text-muted)]">—</div>}
                  </div>
                </Link>
              );
            })}
          </div>
        )}
        {!showAll && filteredRS.length > 50 && rsFilter !== 'watchlist' && (
          <button onClick={() => setShowAll(true)}
            className="w-full mt-2 py-2 text-body text-accent hover:underline">
            Show all {filteredRS.length} stocks
          </button>
        )}
      </div>
    );
  }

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
      {/* Single column layout */}
      <div className="h-full overflow-y-auto scrollbar-hide">
        <div className="max-w-5xl mx-auto p-4 space-y-4">
          {/* Regime + Rotation side by side on desktop */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {regimePanel}
            {rotationPanel}
          </div>

          {/* FII/DII + Heatmap side by side */}
          <div className="grid grid-cols-1 md:grid-cols-[1fr_2fr] gap-4">

          {/* FII/DII Flows */}
          {fiiDii.length > 0 ? (() => {
            const today = fiiDii[0] || {}
            const week = fiiDii.slice(0, 5)
            const month = fiiDii.slice(0, 22)
            const sum = (arr: any[], key: string) => Math.round(arr.reduce((a, d) => a + (d[key] || 0), 0))
            const fiiWeek = sum(week, 'fii_net'), diiWeek = sum(week, 'dii_net')
            const fiiMonth = sum(month, 'fii_net'), diiMonth = sum(month, 'dii_net')
            const fmt = (v: number) => {
              const abs = Math.abs(v)
              const s = abs >= 10000 ? `${(abs / 1000).toFixed(0)}K` : abs >= 1000 ? `${(abs / 1000).toFixed(1)}K` : `${abs}`
              return `${v >= 0 ? '+' : '-'}₹${s} Cr`
            }
            const fiiStreak = fiiDii.findIndex(d => (d.fii_net || 0) >= 0)
            const diiStreak = fiiDii.findIndex(d => (d.dii_net || 0) <= 0)
            const summary = today.fii_net < 0 && today.dii_net > 0 ? 'FII selling, DII absorbing'
              : today.fii_net > 0 && today.dii_net > 0 ? 'Both FII & DII buying — strong inflows'
              : today.fii_net > 0 && today.dii_net < 0 ? 'FII buying, DII booking profits'
              : 'Both FII & DII selling — risk-off'

            const rows = [
              { label: 'Today', fii: today.fii_net || 0, dii: today.dii_net || 0 },
              { label: 'Week', fii: fiiWeek, dii: diiWeek },
              { label: 'Month', fii: fiiMonth, dii: diiMonth },
            ]
            const maxBar = Math.max(...rows.flatMap(r => [Math.abs(r.fii), Math.abs(r.dii)]), 1)

            return (
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
                <div className="flex items-center mb-3">
                  <span className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)]">FII / DII Flows</span>
                  {fiiStreak > 1 && <span className="ml-2 text-[9px] text-bear opacity-60">FII {fiiStreak}d sell</span>}
                  {diiStreak > 1 && <span className="ml-2 text-[9px] text-bull opacity-60">DII {diiStreak}d buy</span>}
                </div>
                <div className="space-y-3">
                  {rows.map(r => (
                    <div key={r.label}>
                      <div className="text-[9px] text-[var(--text-muted)] uppercase mb-1">{r.label}</div>
                      {[{ label: 'FII', val: r.fii }, { label: 'DII', val: r.dii }].map(f => (
                        <div key={f.label} className="flex items-center gap-2 h-5">
                          <span className="text-[9px] text-[var(--text-muted)] w-6">{f.label}</span>
                          <div className="flex-1 h-2 bg-[var(--surface-light)] rounded-full overflow-hidden">
                            <div className={`h-full rounded-full ${f.val >= 0 ? 'bg-bull/60' : 'bg-bear/60'}`}
                              style={{ width: `${Math.min(Math.abs(f.val) / maxBar * 100, 100)}%` }} />
                          </div>
                          <span className={`text-[10px] font-mono font-semibold w-[72px] text-right ${f.val >= 0 ? 'text-bull' : 'text-bear'}`}>{fmt(f.val)}</span>
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
                <div className="text-[10px] text-[var(--text-muted)] mt-2 opacity-60">{summary}</div>
              </div>
            )
          })() : <div />}

          {/* Sector Heatmap */}
          {sectors.filter(s => s.sector !== 'Nifty 50' && !s.sector.includes('Midcap') && !s.sector.includes('Smallcap')).length > 0 && (() => {
            const heatSectors = sectors
              .filter(s => s.sector !== 'Nifty 50' && !s.sector.includes('Midcap') && !s.sector.includes('Smallcap'))
              .map(s => {
                const sChanges = (s as any).changes || {}
                const chg = sChanges[rsPeriod] ?? s.weekly_changes?.[0] ?? s.daily_change ?? 0
                return { name: s.sector.replace(/^(Nifty |NIFTY )/, ''), change: chg, pe: s.pe }
              })
              .sort((a, b) => Math.abs(b.change) - Math.abs(a.change))
            const maxChg = Math.max(...heatSectors.map(s => Math.abs(s.change)), 0.5)

            const heatColor = (v: number) => {
              const intensity = Math.min(Math.abs(v) / maxChg, 1)
              if (v >= 0) return `rgba(34,197,94,${0.15 + intensity * 0.55})`
              return `rgba(239,68,68,${0.15 + intensity * 0.55})`
            }

            return (
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
                <div className="flex items-center mb-3">
                  <span className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)]">Sector Heatmap</span>
                  <span className="text-[9px] text-[var(--text-muted)] opacity-40 ml-2">{rsPeriod.toUpperCase()} change</span>
                </div>
                {/* Weighted treemap: top movers get more space */}
                {(() => {
                  const totalWeight = heatSectors.reduce((a, s) => a + Math.abs(s.change) + 0.5, 0)
                  // Split into rows of ~3-4 items, weighted by change magnitude
                  const rows: typeof heatSectors[] = []
                  let row: typeof heatSectors = [], rowWeight = 0
                  const targetRowWeight = totalWeight / Math.ceil(heatSectors.length / 4)
                  for (const s of heatSectors) {
                    const w = Math.abs(s.change) + 0.5
                    row.push(s)
                    rowWeight += w
                    if (rowWeight >= targetRowWeight && row.length >= 2) {
                      rows.push(row); row = []; rowWeight = 0
                    }
                  }
                  if (row.length) rows.push(row)
                  return (
                    <div className="space-y-1">
                      {rows.map((r, ri) => {
                        const rTotal = r.reduce((a, s) => a + Math.abs(s.change) + 0.5, 0)
                        return (
                          <div key={ri} className="flex gap-1" style={{ height: 56 }}>
                            {r.map(s => {
                              const flex = (Math.abs(s.change) + 0.5) / rTotal
                              return (
                                <button key={s.name} onClick={() => setRsFilter(rsFilter === s.name ? 'all' : s.name)}
                                  className={`rounded-md transition border flex flex-col items-center justify-center overflow-hidden ${rsFilter === s.name ? 'border-accent/50 ring-1 ring-accent/30' : 'border-transparent'}`}
                                  style={{ backgroundColor: heatColor(s.change), flex }}>
                                  <div className="text-[9px] font-medium text-[var(--text)] truncate px-1 leading-tight">{s.name}</div>
                                  <div className={`text-[13px] font-mono font-bold ${s.change >= 0 ? 'text-bull' : 'text-bear'}`}>
                                    {s.change >= 0 ? '+' : ''}{s.change.toFixed(1)}%
                                  </div>
                                </button>
                              )
                            })}
                          </div>
                        )
                      })}
                    </div>
                  )
                })()}
              </div>
            )
          })() || <div />}

          </div>{/* end FII/DII + Heatmap grid */}

          {/* Market Cap Breadth */}
          {breadth?.mcap_breadth && Object.keys(breadth.mcap_breadth).length > 0 && (
            <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4">
              <div className="text-label font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-3">Breadth by Market Cap</div>
              <div className="space-y-2">
                {(['large', 'mid', 'small'] as const).map(bucket => {
                  const d = breadth.mcap_breadth?.[bucket]
                  if (!d) return null
                  const pct50 = d.above_50_pct
                  const label = bucket === 'large' ? 'Large Cap' : bucket === 'mid' ? 'Mid Cap' : 'Small Cap'
                  const sub = bucket === 'large' ? '≥ ₹20K Cr' : bucket === 'mid' ? '₹5K–20K Cr' : '< ₹5K Cr'
                  return (
                    <div key={bucket} className="flex items-center gap-3">
                      <div className="w-[72px] flex-shrink-0">
                        <div className="text-body font-medium">{label}</div>
                        <div className="text-[9px] text-[var(--text-muted)] opacity-50">{sub}</div>
                      </div>
                      <div className="flex-1 h-2 bg-[var(--surface-light)] rounded-full overflow-hidden">
                        <div className={`h-full rounded-full transition-all ${pct50 >= 55 ? 'bg-bull/70' : pct50 >= 40 ? 'bg-yellow-400/70' : 'bg-bear/70'}`}
                          style={{ width: `${pct50}%` }} />
                      </div>
                      <span className="font-mono text-body w-[36px] text-right">{pct50}%</span>
                    </div>
                  )
                })}
              </div>
              {/* Auto-generated reading */}
              {(() => {
                const lg = breadth.mcap_breadth?.large?.above_50_pct ?? 0
                const sm = breadth.mcap_breadth?.small?.above_50_pct ?? 0
                const diff = lg - sm
                const reading = diff > 15 ? 'Large caps holding up while small caps correct — typical late-cycle divergence'
                  : diff < -10 ? 'Small caps leading — risk appetite expanding, early-cycle signal'
                  : Math.min(lg, sm) > 55 ? 'Broad strength across market caps — healthy rally'
                  : Math.max(lg, sm) < 35 ? 'Weakness across all segments — defensive positioning warranted'
                  : 'Mixed breadth — no clear divergence between segments'
                return <div className="text-label text-[var(--text-muted)] mt-2 opacity-60">{reading}</div>
              })()}
            </div>
          )}

          {renderStockList()}
        </div>
      </div>
    </div>
  )
}
