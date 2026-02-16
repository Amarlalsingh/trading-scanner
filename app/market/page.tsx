'use client'

import { useState, useEffect } from 'react'
import Link from 'next/link'

interface Sector { sector: string; close: number; daily_change: number; pe: number | null; weekly_changes: number[]; avg_weekly: number }
interface StockRS { symbol: string; price: number; rs: number; stock_change: number; nifty_change: number; changes: { '1w'?: number; '1m'?: number; '3m'?: number } }
interface Surfer { symbol: string; ema: string; style: string; ema_value: number; price: number; distance_pct: number; above_pct: number; bounces: number; status: string }

export default function Market() {
  const [sectors, setSectors] = useState<Sector[]>([])
  const [stocks, setStocks] = useState<StockRS[]>([])
  const [surfers, setSurfers] = useState<Surfer[]>([])
  const [tab, setTab] = useState<'sectors' | 'strength' | 'surfers'>('sectors')
  const [loading, setLoading] = useState(true)
  const [surfersLoading, setSurfersLoading] = useState(false)

  const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'https://trading-scanner-api.onrender.com'

  useEffect(() => {
    Promise.all([
      fetch(`${apiUrl}/api/sectors`).then(r => r.json()).catch(() => []),
      fetch(`${apiUrl}/api/strength`).then(r => r.json()).catch(() => []),
    ]).then(([s, st]) => { setSectors(s); setStocks(st) }).finally(() => setLoading(false))
  }, [])

  // Load surfers only when tab is selected
  useEffect(() => {
    if (tab === 'surfers' && surfers.length === 0 && !surfersLoading) {
      setSurfersLoading(true)
      fetch(`${apiUrl}/api/surfers`).then(r => r.json()).then(setSurfers).catch(() => {}).finally(() => setSurfersLoading(false))
    }
  }, [tab])

  if (loading) return <div className="flex items-center justify-center h-[80vh] text-gray-500">Loading market data...</div>

  return (
    <div className="max-w-3xl mx-auto p-4">
      <div className="flex items-center gap-4 mb-6">
        <Link href="/" className="text-gray-500 hover:text-white text-sm">← Scanner</Link>
        <h1 className="text-2xl font-bold">📊 Market</h1>
        <div className="flex-1" />
        <div className="flex gap-1 text-sm">
          {(['sectors', 'strength', 'surfers'] as const).map(t => (
            <button key={t} onClick={() => setTab(t)}
              className={`px-3 py-1 rounded transition ${tab === t ? 'bg-gray-700 text-white' : 'text-gray-500 hover:text-gray-300'}`}>
              {t === 'sectors' ? '🏭 Sectors' : t === 'strength' ? '💪 Strength' : '🏄 Surfers'}
            </button>
          ))}
        </div>
      </div>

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
              {s.pe && <span className="text-[10px] text-gray-500">PE {s.pe}</span>}
            </div>
          ))}
        </div>
      ) : tab === 'strength' ? (
        <div className="space-y-2">
          <p className="text-xs text-gray-500 mb-3">Watchlist stocks ranked by relative strength vs Nifty 50. Higher RS = outperforming the market.</p>
          {stocks.map((s, i) => (
            <div key={i} className="flex items-center gap-3 p-3 bg-surface rounded-lg border border-gray-800">
              <span className="text-sm font-semibold min-w-[100px]">
                <Link href={`/stock/${s.symbol}`} className="hover:text-blue-400 transition">{s.symbol}</Link>
              </span>
              <span className="font-mono text-sm min-w-[70px] text-right">₹{s.price.toLocaleString('en-IN')}</span>
              <div className="flex gap-2 flex-1">
                {Object.entries(s.changes).map(([period, pct]) => (
                  <span key={period} className={`px-1.5 py-0.5 rounded text-[10px] font-mono ${(pct as number) >= 0 ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear'}`}>
                    {period}: {(pct as number) >= 0 ? '+' : ''}{pct}%
                  </span>
                ))}
              </div>
              <span className={`font-mono text-sm font-bold min-w-[60px] text-right ${s.rs >= 0 ? 'text-bull' : 'text-bear'}`}>
                RS {s.rs >= 0 ? '+' : ''}{s.rs}
              </span>
            </div>
          ))}
        </div>
      ) : tab === 'surfers' ? (
        <div className="space-y-2">
          <p className="text-xs text-gray-500 mb-3">Stocks riding above key EMAs. Entry = bounce confirmed off EMA. Near EMA = potential entry tomorrow.</p>
          {surfersLoading ? (
            <p className="text-center py-8 text-gray-500">Loading surfers...</p>
          ) : surfers.length === 0 ? (
            <p className="text-center py-8 text-gray-500">No surfer stocks found</p>
          ) : surfers.map((s, i) => (
            <div key={i} className="flex items-center gap-3 p-3 bg-surface rounded-lg border border-gray-200 dark:border-gray-800">
              <span className={`text-[10px] px-1.5 py-0.5 rounded font-bold min-w-[65px] text-center ${
                s.status === 'EXIT' ? 'bg-bear/20 text-bear' :
                s.status === 'ENTRY' ? 'bg-bull/20 text-bull' :
                s.status === 'NEAR_EMA' ? 'bg-yellow-500/20 text-yellow-400' :
                s.status === 'CAUTION' ? 'bg-orange-500/20 text-orange-400' :
                'bg-blue-500/10 text-blue-400'
              }`}>{s.status.replace('_', ' ')}</span>
              <Link href={`/stock/${s.symbol}`} className="font-semibold text-sm min-w-[100px] hover:text-blue-400 transition">{s.symbol}</Link>
              <span className={`text-[10px] px-1 py-0.5 rounded ${
                (s as any).style === 'momentum' ? 'bg-purple-500/10 text-purple-400' :
                (s as any).style === 'swing' ? 'bg-blue-500/10 text-blue-400' :
                'bg-gray-500/10 text-gray-400'
              }`}>{s.ema}</span>
              <span className="font-mono text-sm">₹{s.price.toLocaleString('en-IN')}</span>
              <span className={`font-mono text-xs ${s.distance_pct >= 0 ? 'text-bull' : 'text-bear'}`}>
                {s.distance_pct >= 0 ? '+' : ''}{s.distance_pct}%
              </span>
              <span className="text-xs text-gray-500">{s.bounces}x</span>
              <span className="text-xs text-gray-500">{s.above_pct}%↑</span>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}
