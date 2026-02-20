'use client'

import { useState, useEffect } from 'react'
import { supabase } from '../lib/supabase'
import Link from 'next/link'

interface Sector { sector: string; close: number; daily_change: number; pe: number | null; weekly_changes: number[]; avg_weekly: number; momentum?: number }
interface StockRS { symbol: string; price: number; rs: number; stock_change: number; nifty_change: number; changes: { '1w'?: number; '1m'?: number; '3m'?: number }; sector?: string }
interface Breadth { total: number; above_200_sma: number; above_200_pct: number; above_50_sma: number; above_50_pct: number; new_52w_highs: number; new_52w_lows: number; date?: string }

type StrengthFilter = 'all' | 'watchlist' | string  // string = sector name

export default function Market() {
  const [sectors, setSectors] = useState<Sector[]>([])
  const [watchlistRS, setWatchlistRS] = useState<StockRS[]>([])
  const [topRS, setTopRS] = useState<StockRS[]>([])
  const [sectorRS, setSectorRS] = useState<Record<string, StockRS[]>>({})
  const [breadth, setBreadth] = useState<Breadth | null>(null)
  const [breadthHistory, setBreadthHistory] = useState<Breadth[]>([])
  const [tab, setTab] = useState<'sectors' | 'strength'>('sectors')
  const [rsFilter, setRsFilter] = useState<StrengthFilter>('all')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const load = async () => {
      try {
        const { data } = await supabase.from('market_cache').select('sector, data').order('sector')
        if (data) {
          const breadthRow = data.find(r => r.sector === '_breadth')
          if (breadthRow) setBreadth(breadthRow.data as Breadth)
          const histRows = data.filter(r => r.sector.startsWith('_breadth_'))
            .map(r => r.data as Breadth)
            .sort((a, b) => (b.date || '').localeCompare(a.date || ''))
            .slice(0, 20)
          setBreadthHistory(histRows)
          const topRsRow = data.find(r => r.sector === '_top_rs')
          if (topRsRow) setTopRS(topRsRow.data as StockRS[])
          // Per-sector RS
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

  // Derive sector list from per-sector RS data
  const rsSectors = Object.keys(sectorRS).sort()

  // Filter RS stocks based on dropdown
  const filteredRS = rsFilter === 'watchlist' ? watchlistRS
    : rsFilter === 'all' ? topRS.slice(0, 10)
    : (sectorRS[rsFilter] || []).slice(0, 10)

  if (loading) return <div className="flex items-center justify-center h-[80vh] text-gray-500">Loading market data...</div>

  return (
    <div className="max-w-3xl mx-auto p-4 h-[calc(100vh-52px)] overflow-y-auto">
      <div className="flex items-center gap-4 mb-6">
        <Link href="/" className="text-gray-500 hover:text-white text-sm">← Scanner</Link>
        <h1 className="text-2xl font-bold">📊 Market</h1>
        <div className="flex-1" />
        <div className="flex gap-1 text-sm">
          {(['sectors', 'strength'] as const).map(t => (
            <button key={t} onClick={() => setTab(t)}
              className={`px-3 py-1 rounded transition ${tab === t ? 'bg-gray-700 text-white' : 'text-gray-500 hover:text-gray-300'}`}>
              {t === 'sectors' ? '🏭 Sectors' : '💪 Strength'}
            </button>
          ))}
        </div>
      </div>

      {breadth && (() => {
        const healthBg = breadth.above_200_pct >= 60 ? 'bg-bull/10 border-bull/20' : breadth.above_200_pct >= 40 ? 'bg-yellow-500/10 border-yellow-500/20' : 'bg-bear/10 border-bear/20'
        return (
          <div className={`rounded-lg border p-3 mb-4 flex flex-wrap gap-x-6 gap-y-1 text-sm ${healthBg}`}>
            <span className="font-semibold">
              {breadth.above_200_pct >= 60 ? '🟢' : breadth.above_200_pct >= 40 ? '🟡' : '🔴'} Market Breadth
            </span>
            <span><span className="text-gray-500">Above 200 SMA</span> <span className="font-mono font-bold">{breadth.above_200_pct}%</span> <span className="text-gray-600 text-xs">({breadth.above_200_sma}/{breadth.total})</span></span>
            <span><span className="text-gray-500">Above 50 SMA</span> <span className="font-mono font-bold">{breadth.above_50_pct}%</span></span>
            <span><span className="text-gray-500">52W</span> <span className="font-mono text-bull">{breadth.new_52w_highs} highs</span> <span className="text-gray-600">/</span> <span className="font-mono text-bear">{breadth.new_52w_lows} lows</span></span>
          </div>
        )
      })()}

      {breadthHistory.length >= 2 && (() => {
        const weekly = breadthHistory.filter((_, i) => i % 5 === 0).slice(0, 5).reverse()
        if (weekly.length < 2) return null
        const oldest = weekly[0]
        const delta200 = breadth!.above_200_pct - oldest.above_200_pct
        const delta50 = breadth!.above_50_pct - oldest.above_50_pct
        return (
          <div className="flex items-center gap-4 text-[11px] text-gray-500 mb-4 -mt-2 px-1">
            <span>Trend ({weekly.length}w):</span>
            <span>200 SMA {weekly.map((w, i) => <span key={i} className={`font-mono mx-0.5 ${w.above_200_pct >= 60 ? 'text-bull' : w.above_200_pct >= 40 ? 'text-yellow-400' : 'text-bear'}`}>{w.above_200_pct}</span>)} → <span className={`font-bold ${delta200 > 0 ? 'text-bull' : delta200 < 0 ? 'text-bear' : ''}`}>{delta200 > 0 ? '+' : ''}{delta200.toFixed(1)}</span></span>
            <span>50 SMA {weekly.map((w, i) => <span key={i} className={`font-mono mx-0.5 ${w.above_50_pct >= 60 ? 'text-bull' : w.above_50_pct >= 40 ? 'text-yellow-400' : 'text-bear'}`}>{w.above_50_pct}</span>)} → <span className={`font-bold ${delta50 > 0 ? 'text-bull' : delta50 < 0 ? 'text-bear' : ''}`}>{delta50 > 0 ? '+' : ''}{delta50.toFixed(1)}</span></span>
          </div>
        )
      })()}

      {tab === 'sectors' ? (
        <div className="space-y-2">
          <p className="text-xs text-gray-500 mb-3">Sectoral indices ranked by average weekly performance. Green = outperforming.</p>
          {sectors.map((s, i) => (
            <div key={i} className="flex items-center gap-3 p-3 bg-surface rounded-lg border border-gray-800">
              <span className="text-sm font-semibold min-w-[180px]">{s.sector}</span>
              <span className="font-mono text-sm min-w-[70px] text-right">{s.close.toLocaleString('en-IN')}</span>
              <span className={`font-mono text-xs min-w-[50px] text-right ${s.daily_change >= 0 ? 'text-bull' : 'text-bear'}`}>
                {s.daily_change >= 0 ? '+' : ''}{s.daily_change}%
              </span>
              <div className="flex gap-1 flex-1">
                {s.weekly_changes.map((w, j) => (
                  <span key={j} className={`px-1.5 py-0.5 rounded text-[10px] font-mono ${w >= 0 ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear'}`}>
                    {w >= 0 ? '+' : ''}{w}%
                  </span>
                ))}
              </div>
              <span className={`font-mono text-xs font-bold ${s.avg_weekly >= 0 ? 'text-bull' : 'text-bear'}`}>
                avg {s.avg_weekly >= 0 ? '+' : ''}{s.avg_weekly}%
              </span>
              {s.momentum != null && s.momentum !== 0 && (
                <span className={`text-[10px] font-bold ${s.momentum > 0 ? 'text-bull' : 'text-bear'}`} title="Acceleration: this week vs last week">
                  {s.momentum > 0 ? '▲' : '▼'}
                </span>
              )}
              {s.pe && <span className="text-[10px] text-gray-500">PE {s.pe}</span>}
            </div>
          ))}
        </div>
      ) : (
        <div className="space-y-2">
          <div className="flex items-center gap-3 mb-3">
            <p className="text-xs text-gray-500">Stocks ranked by relative strength vs Nifty 50.</p>
            <div className="flex-1" />
            <select value={rsFilter} onChange={e => setRsFilter(e.target.value)}
              className="text-xs bg-gray-800 border border-gray-700 rounded px-2 py-1 text-gray-300">
              <option value="all">🔥 Top RS (All)</option>
              <option value="watchlist">⭐ Watchlist</option>
              {rsSectors.map(s => <option key={s} value={s}>🏭 {s}</option>)}
            </select>
          </div>
          {filteredRS.length === 0 && <p className="text-center text-gray-600 py-8">No data{rsFilter !== 'all' ? ' for this filter' : ''}</p>}
          {filteredRS.map((s, i) => (
            <div key={i} className="flex items-center gap-3 p-3 bg-surface rounded-lg border border-gray-800">
              <span className="text-gray-600 text-xs font-mono w-5 text-right">{i + 1}</span>
              <span className="text-sm font-semibold min-w-[90px]">
                <Link href={`/stock/${s.symbol}`} className="hover:text-blue-400 transition">{s.symbol}</Link>
              </span>
              {s.sector && <span className="text-[10px] text-gray-600 min-w-[60px] truncate">{s.sector}</span>}
              <span className="font-mono text-sm min-w-[70px] text-right">₹{s.price.toLocaleString('en-IN')}</span>
              <div className="flex gap-2 flex-1">
                {(['1w', '1m', '3m'] as const).map(period => {
                  const pct = s.changes[period]
                  return pct != null ? (
                    <span key={period} className={`px-1.5 py-0.5 rounded text-[10px] font-mono ${pct >= 0 ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear'}`}>
                      {period.toUpperCase()}: {pct >= 0 ? '+' : ''}{pct}%
                    </span>
                  ) : null
                })}
              </div>
              <span className={`font-mono text-sm font-bold min-w-[60px] text-right ${s.rs >= 0 ? 'text-bull' : 'text-bear'}`}>
                RS {s.rs >= 0 ? '+' : ''}{s.rs}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
