'use client'

import { useState, useEffect } from 'react'
import { supabase } from '../lib/supabase'
import Link from 'next/link'

interface Sector { sector: string; close: number; daily_change: number; pe: number | null; weekly_changes: number[]; avg_weekly: number; momentum?: number }
interface StockRS { symbol: string; price: number; rs: number; stock_change: number; nifty_change: number; changes: { '1w'?: number; '1m'?: number; '3m'?: number }; sector?: string }
interface Breadth { total: number; above_200_sma: number; above_200_pct: number; above_50_sma: number; above_50_pct: number; new_52w_highs: number; new_52w_lows: number; date?: string }

type StrengthFilter = 'all' | 'watchlist' | string

// Visual bar: filled proportionally
function Bar({ value, max, color }: { value: number; max: number; color: string }) {
  const pct = Math.min(Math.abs(value) / max * 100, 100)
  return (
    <div className="h-1.5 w-full bg-gray-800 rounded-full overflow-hidden">
      <div className={`h-full rounded-full ${color}`} style={{ width: `${pct}%` }} />
    </div>
  )
}

// Gauge bar for breadth
function Gauge({ value, label, sub }: { value: number; label: string; sub?: string }) {
  const color = value >= 60 ? 'bg-bull' : value >= 40 ? 'bg-yellow-500' : 'bg-bear'
  return (
    <div className="flex-1 min-w-[120px]">
      <div className="flex justify-between text-[11px] mb-1">
        <span className="text-gray-500">{label}</span>
        <span className="font-mono font-bold">{value}%</span>
      </div>
      <div className="h-2 bg-gray-800 rounded-full overflow-hidden">
        <div className={`h-full rounded-full transition-all ${color}`} style={{ width: `${value}%` }} />
      </div>
      {sub && <div className="text-[10px] text-gray-600 mt-0.5">{sub}</div>}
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
  const filteredRS = rsFilter === 'watchlist' ? watchlistRS
    : rsFilter === 'all' ? topRS.slice(0, 10)
    : (sectorRS[rsFilter] || []).slice(0, 10)

  // Max RS for bar scaling
  const maxRS = Math.max(...filteredRS.map(s => Math.abs(s.rs)), 1)
  // Max avg weekly for sector bar scaling
  const maxAvg = Math.max(...sectors.map(s => Math.abs(s.avg_weekly)), 0.1)

  if (loading) return <div className="flex items-center justify-center h-[80vh] text-gray-500">Loading market data...</div>

  return (
    <div className="max-w-3xl mx-auto p-4 h-[calc(100vh-52px)] overflow-y-auto">
      {/* Header */}
      <div className="flex items-center gap-4 mb-5">
        <Link href="/" className="text-gray-500 hover:text-white text-sm">← Scanner</Link>
        <h1 className="text-xl font-bold">📊 Market</h1>
        <div className="flex-1" />
        <div className="flex gap-1 text-xs">
          {(['sectors', 'strength'] as const).map(t => (
            <button key={t} onClick={() => setTab(t)}
              className={`px-3 py-1.5 rounded-lg transition ${tab === t ? 'bg-gray-700 text-white' : 'text-gray-500 hover:text-gray-300'}`}>
              {t === 'sectors' ? '🏭 Sectors' : '💪 Strength'}
            </button>
          ))}
        </div>
      </div>

      {/* Breadth gauges */}
      {breadth && (
        <div className={`rounded-xl border p-4 mb-4 ${
          breadth.above_200_pct >= 60 ? 'border-bull/20 bg-bull/5' :
          breadth.above_200_pct >= 40 ? 'border-yellow-500/20 bg-yellow-500/5' :
          'border-bear/20 bg-bear/5'
        }`}>
          <div className="flex items-center gap-2 mb-3">
            <span className="text-sm font-semibold">
              {breadth.above_200_pct >= 60 ? '🟢' : breadth.above_200_pct >= 40 ? '🟡' : '🔴'} Market Breadth
            </span>
            {breadthHistory.length >= 2 && (() => {
              const weekly = breadthHistory.filter((_, i) => i % 5 === 0).slice(0, 5).reverse()
              if (weekly.length < 2) return null
              const delta = breadth.above_200_pct - weekly[0].above_200_pct
              return delta !== 0 ? (
                <span className={`text-[10px] font-bold ${delta > 0 ? 'text-bull' : 'text-bear'}`}>
                  {delta > 0 ? '▲' : '▼'} {Math.abs(delta).toFixed(1)} ({weekly.length}w)
                </span>
              ) : null
            })()}
            <div className="flex-1" />
            <div className="flex gap-3 text-xs">
              <span><span className="text-bull font-mono font-bold">{breadth.new_52w_highs}</span> <span className="text-gray-600">new highs</span></span>
              <span><span className="text-bear font-mono font-bold">{breadth.new_52w_lows}</span> <span className="text-gray-600">new lows</span></span>
            </div>
          </div>
          <div className="flex gap-6">
            <Gauge value={breadth.above_200_pct} label="Above 200 SMA" sub={`${breadth.above_200_sma} of ${breadth.total} stocks`} />
            <Gauge value={breadth.above_50_pct} label="Above 50 SMA" sub={`${breadth.above_50_sma} of ${breadth.total} stocks`} />
          </div>
        </div>
      )}

      {/* Sectors tab */}
      {tab === 'sectors' ? (
        <div className="space-y-1">
          {sectors.map((s, i) => {
            const intensity = Math.min(Math.abs(s.avg_weekly) / 3, 1)
            const bg = s.avg_weekly >= 0
              ? `rgba(34, 197, 94, ${intensity * 0.08})`
              : `rgba(239, 68, 68, ${intensity * 0.08})`
            return (
              <button key={i} onClick={() => { setTab('strength'); setRsFilter(s.sector) }}
                className="w-full text-left rounded-lg border border-gray-800/50 hover:border-gray-700 transition p-3"
                style={{ background: bg }}>
                <div className="flex items-center gap-3">
                  <div className="min-w-[140px]">
                    <div className="text-sm font-semibold">{s.sector.replace('Nifty ', '').replace('NIFTY ', '')}</div>
                    <div className="text-[10px] text-gray-600 font-mono">{s.close.toLocaleString('en-IN')}</div>
                  </div>
                  <span className={`font-mono text-xs min-w-[45px] text-right ${s.daily_change >= 0 ? 'text-bull' : 'text-bear'}`}>
                    {s.daily_change >= 0 ? '+' : ''}{s.daily_change}%
                  </span>
                  <div className="flex gap-1 flex-1 justify-end">
                    {s.weekly_changes.map((w, j) => (
                      <span key={j} className={`w-[38px] text-center py-0.5 rounded text-[10px] font-mono ${
                        w >= 0 ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear'
                      }`}>
                        {w >= 0 ? '+' : ''}{w}
                      </span>
                    ))}
                  </div>
                  <div className="min-w-[60px] text-right">
                    <span className={`font-mono text-xs font-bold ${s.avg_weekly >= 0 ? 'text-bull' : 'text-bear'}`}>
                      {s.avg_weekly >= 0 ? '+' : ''}{s.avg_weekly}%
                    </span>
                    {s.momentum != null && s.momentum !== 0 && (
                      <span className={`ml-1 text-[10px] font-bold ${s.momentum > 0 ? 'text-bull' : 'text-bear'}`}>
                        {s.momentum > 0 ? '▲' : '▼'}
                      </span>
                    )}
                  </div>
                </div>
                <div className="mt-1.5">
                  <Bar value={s.avg_weekly} max={maxAvg} color={s.avg_weekly >= 0 ? 'bg-bull/60' : 'bg-bear/60'} />
                </div>
              </button>
            )
          })}
        </div>
      ) : (
        /* Strength tab */
        <div>
          <div className="flex items-center gap-3 mb-3">
            <select value={rsFilter} onChange={e => setRsFilter(e.target.value)}
              className="text-xs bg-gray-800 border border-gray-700 rounded-lg px-3 py-1.5 text-gray-300">
              <option value="all">🔥 Top RS (All)</option>
              <option value="watchlist">⭐ Watchlist</option>
              {rsSectors.map(s => <option key={s} value={s}>🏭 {s}</option>)}
            </select>
            <div className="flex-1" />
            <span className="text-[10px] text-gray-600">{filteredRS.length} stocks · RS vs Nifty 50 (60d)</span>
          </div>
          {filteredRS.length === 0 && <p className="text-center text-gray-600 py-12">No data{rsFilter !== 'all' ? ' for this filter' : ''}</p>}
          <div className="space-y-1">
            {filteredRS.map((s, i) => (
              <div key={i} className="rounded-lg border border-gray-800/50 p-3 hover:border-gray-700 transition">
                <div className="flex items-center gap-3">
                  <span className="text-gray-600 text-[10px] font-mono w-4 text-right">{i + 1}</span>
                  <div className="min-w-[80px]">
                    <Link href={`/stock/${s.symbol}`} className="text-sm font-semibold hover:text-blue-400 transition">{s.symbol}</Link>
                    {s.sector && <div className="text-[10px] text-gray-600 truncate max-w-[80px]">{s.sector}</div>}
                  </div>
                  <span className="font-mono text-xs text-gray-400 min-w-[65px] text-right">₹{s.price.toLocaleString('en-IN')}</span>
                  <div className="flex gap-1.5 flex-1 justify-end">
                    {(['1w', '1m', '3m'] as const).map(period => {
                      const pct = s.changes[period]
                      return pct != null ? (
                        <span key={period} className={`px-1.5 py-0.5 rounded text-[10px] font-mono ${pct >= 0 ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear'}`}>
                          {period.toUpperCase()} {pct >= 0 ? '+' : ''}{pct}
                        </span>
                      ) : null
                    })}
                  </div>
                  <span className={`font-mono text-sm font-bold min-w-[55px] text-right ${s.rs >= 0 ? 'text-bull' : 'text-bear'}`}>
                    {s.rs >= 0 ? '+' : ''}{s.rs}
                  </span>
                </div>
                <div className="mt-1.5">
                  <Bar value={s.rs} max={maxRS} color={s.rs >= 0 ? 'bg-bull/60' : 'bg-bear/60'} />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
