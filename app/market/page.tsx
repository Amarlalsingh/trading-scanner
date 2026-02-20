'use client'

import { useState, useEffect } from 'react'
import { supabase } from '../lib/supabase'
import Link from 'next/link'

interface Sector { sector: string; close: number; daily_change: number; pe: number | null; weekly_changes: number[]; avg_weekly: number; momentum?: number }
interface StockRS { symbol: string; price: number; rs: number; stock_change: number; nifty_change: number; changes: { '1w'?: number; '1m'?: number; '3m'?: number }; sector?: string }
interface Breadth { total: number; above_200_sma: number; above_200_pct: number; above_50_sma: number; above_50_pct: number; new_52w_highs: number; new_52w_lows: number; date?: string }

type StrengthFilter = 'all' | 'watchlist' | string

function Gauge({ value, label, sub }: { value: number; label: string; sub?: string }) {
  const color = value >= 60 ? 'bg-bull/70' : value >= 40 ? 'bg-yellow-400/70' : 'bg-bear/70'
  return (
    <div className="flex-1 min-w-[120px]">
      <div className="flex justify-between text-[11px] mb-1.5">
        <span className="text-[var(--text-muted)]">{label}</span>
        <span className="font-mono font-semibold">{value}%</span>
      </div>
      <div className="h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
        <div className={`h-full rounded-full transition-all duration-500 ${color}`} style={{ width: `${value}%` }} />
      </div>
      {sub && <div className="text-[10px] text-[var(--text-muted)] mt-1 opacity-60">{sub}</div>}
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
  const maxRS = Math.max(...filteredRS.map(s => Math.abs(s.rs)), 1)

  if (loading) return <div className="flex items-center justify-center h-[80vh] text-[var(--text-muted)]">Loading...</div>

  return (
    <div className="max-w-3xl mx-auto px-4 py-5 h-[calc(100vh-52px)] overflow-y-auto">
      {/* Header */}
      <div className="flex items-center gap-4 mb-5">
        <Link href="/" className="text-[var(--text-muted)] hover:text-[var(--text)] text-sm transition">←</Link>
        <h1 className="text-lg font-semibold tracking-tight">Market</h1>
        <div className="flex-1" />
        <div className="flex bg-[var(--surface)] rounded-lg p-0.5 border border-[var(--border)]">
          {(['sectors', 'strength'] as const).map(t => (
            <button key={t} onClick={() => setTab(t)}
              className={`px-3 py-1 rounded-md text-xs font-medium transition ${
                tab === t ? 'bg-[var(--surface-light)] text-[var(--text)] shadow-sm' : 'text-[var(--text-muted)] hover:text-[var(--text)]'
              }`}>
              {t === 'sectors' ? 'Sectors' : 'Strength'}
            </button>
          ))}
        </div>
      </div>

      {/* Breadth */}
      {breadth && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 mb-5">
          <div className="flex items-center gap-2 mb-4">
            <div className={`w-2 h-2 rounded-full ${
              breadth.above_200_pct >= 60 ? 'bg-bull' : breadth.above_200_pct >= 40 ? 'bg-yellow-400' : 'bg-bear'
            }`} />
            <span className="text-xs font-semibold tracking-wide uppercase text-[var(--text-muted)]">Market Breadth</span>
            {breadthHistory.length >= 2 && (() => {
              const weekly = breadthHistory.filter((_, i) => i % 5 === 0).slice(0, 5).reverse()
              if (weekly.length < 2) return null
              const delta = breadth.above_200_pct - weekly[0].above_200_pct
              return delta !== 0 ? (
                <span className={`text-[10px] font-medium ${delta > 0 ? 'text-bull' : 'text-bear'}`}>
                  {delta > 0 ? '↑' : '↓'}{Math.abs(delta).toFixed(1)} over {weekly.length}w
                </span>
              ) : null
            })()}
            <div className="flex-1" />
            <div className="flex gap-4 text-[11px]">
              <span className="text-bull font-mono">{breadth.new_52w_highs} highs</span>
              <span className="text-bear font-mono">{breadth.new_52w_lows} lows</span>
            </div>
          </div>
          <div className="flex gap-8">
            <Gauge value={breadth.above_200_pct} label="Above 200 SMA" sub={`${breadth.above_200_sma} of ${breadth.total}`} />
            <Gauge value={breadth.above_50_pct} label="Above 50 SMA" sub={`${breadth.above_50_sma} of ${breadth.total}`} />
          </div>
        </div>
      )}

      {/* Sectors */}
      {tab === 'sectors' ? (
        <div className="space-y-1.5">
          {sectors.map((s, i) => {
            const name = s.sector.replace(/^(Nifty |NIFTY )/, '')
            return (
              <button key={i} onClick={() => { setTab('strength'); setRsFilter(s.sector) }}
                className="card-glow w-full text-left rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3.5 transition">
                <div className="flex items-center gap-3">
                  <div className="min-w-[120px]">
                    <div className="text-sm font-medium">{name}</div>
                    <div className="text-[10px] text-[var(--text-muted)] font-mono mt-0.5">{s.close.toLocaleString('en-IN')}</div>
                  </div>
                  <span className={`font-mono text-xs tabular-nums ${s.daily_change >= 0 ? 'text-bull' : 'text-bear'}`}>
                    {s.daily_change >= 0 ? '+' : ''}{s.daily_change}%
                  </span>
                  <div className="flex gap-1 flex-1 justify-end">
                    {s.weekly_changes.map((w, j) => (
                      <span key={j} className={`w-[36px] text-center py-0.5 rounded text-[10px] font-mono tabular-nums ${
                        w >= 0 ? 'text-bull/80 bg-bull/8' : 'text-bear/80 bg-bear/8'
                      }`}>
                        {w >= 0 ? '+' : ''}{w}
                      </span>
                    ))}
                  </div>
                  <div className="min-w-[55px] text-right flex items-center justify-end gap-1">
                    <span className={`font-mono text-xs font-semibold tabular-nums ${s.avg_weekly >= 0 ? 'text-bull' : 'text-bear'}`}>
                      {s.avg_weekly >= 0 ? '+' : ''}{s.avg_weekly}%
                    </span>
                    {s.momentum != null && s.momentum !== 0 && (
                      <span className={`text-[9px] ${s.momentum > 0 ? 'text-bull/60' : 'text-bear/60'}`}>
                        {s.momentum > 0 ? '↑' : '↓'}
                      </span>
                    )}
                  </div>
                </div>
                {/* Performance bar */}
                <div className="mt-2 h-1 bg-[var(--surface-light)] rounded-full overflow-hidden">
                  <div className={`h-full rounded-full transition-all duration-500 ${s.avg_weekly >= 0 ? 'bg-bull/40' : 'bg-bear/40'}`}
                    style={{ width: `${Math.min(Math.abs(s.avg_weekly) / Math.max(...sectors.map(x => Math.abs(x.avg_weekly)), 0.1) * 100, 100)}%` }} />
                </div>
              </button>
            )
          })}
        </div>
      ) : (
        /* Strength */
        <div>
          <div className="flex items-center gap-3 mb-4">
            <select value={rsFilter} onChange={e => setRsFilter(e.target.value)}
              className="text-xs bg-[var(--surface)] border border-[var(--border)] rounded-lg px-3 py-1.5 text-[var(--text)] focus:outline-none focus:border-accent/50">
              <option value="all">🔥 Top RS (All)</option>
              <option value="watchlist">⭐ Watchlist</option>
              {rsSectors.map(s => <option key={s} value={s}>🏭 {s}</option>)}
            </select>
            <div className="flex-1" />
            <span className="text-[10px] text-[var(--text-muted)]">{filteredRS.length} stocks · 60d vs Nifty</span>
          </div>
          {filteredRS.length === 0 && <p className="text-center text-[var(--text-muted)] py-16 text-sm">No data{rsFilter !== 'all' ? ' for this filter' : ''}</p>}
          <div className="space-y-1.5">
            {filteredRS.map((s, i) => (
              <div key={i} className="card-glow rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3.5">
                <div className="flex items-center gap-3">
                  <span className="text-[var(--text-muted)] text-[10px] font-mono w-4 text-right opacity-50">{i + 1}</span>
                  <div className="min-w-[75px]">
                    <Link href={`/stock/${s.symbol}`} className="text-sm font-medium hover:text-accent transition">{s.symbol}</Link>
                    {s.sector && <div className="text-[10px] text-[var(--text-muted)] truncate max-w-[75px] mt-0.5 opacity-60">{s.sector}</div>}
                  </div>
                  <span className="font-mono text-xs text-[var(--text-muted)] min-w-[60px] text-right tabular-nums">₹{s.price.toLocaleString('en-IN')}</span>
                  <div className="flex gap-1.5 flex-1 justify-end">
                    {(['1w', '1m', '3m'] as const).map(period => {
                      const pct = s.changes[period]
                      return pct != null ? (
                        <span key={period} className={`px-1.5 py-0.5 rounded text-[10px] font-mono tabular-nums ${
                          pct >= 0 ? 'text-bull/80 bg-bull/8' : 'text-bear/80 bg-bear/8'
                        }`}>
                          {period.toUpperCase()} {pct >= 0 ? '+' : ''}{pct}
                        </span>
                      ) : null
                    })}
                  </div>
                  <span className={`font-mono text-sm font-semibold min-w-[50px] text-right tabular-nums ${s.rs >= 0 ? 'text-bull' : 'text-bear'}`}>
                    {s.rs >= 0 ? '+' : ''}{s.rs}
                  </span>
                </div>
                {/* RS bar */}
                <div className="mt-2 h-1 bg-[var(--surface-light)] rounded-full overflow-hidden">
                  <div className={`h-full rounded-full transition-all duration-500 ${s.rs >= 0 ? 'bg-bull/40' : 'bg-bear/40'}`}
                    style={{ width: `${Math.min(Math.abs(s.rs) / maxRS * 100, 100)}%` }} />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
