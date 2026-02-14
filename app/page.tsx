'use client'

import { useState, useEffect } from 'react'
import Link from 'next/link'
import { supabase } from './lib/supabase'
import { ArrowUpIcon, ArrowDownIcon } from '@heroicons/react/24/solid'

interface StockRow {
  symbol: string
  exchange: string
  score: number | null
  signal: string | null
  insight_code: string | null
  price: number | null
  change_pct: number | null
}

export default function Dashboard() {
  const [stocks, setStocks] = useState<StockRow[]>([])
  const [loading, setLoading] = useState(true)
  const [sortKey, setSortKey] = useState<'score' | 'symbol' | 'change_pct'>('score')
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc')

  useEffect(() => { fetchStocks() }, [])

  const fetchStocks = async () => {
    try {
      // Get symbols that have candle data (i.e. ingested)
      const { data: candles } = await supabase
        .from('daily_candles')
        .select('symbol')
      const symbols = Array.from(new Set(candles?.map(c => c.symbol) || []))
      if (!symbols.length) { setLoading(false); return }

      // Get latest 2 candles per symbol for price + change
      const rows: StockRow[] = []
      for (const sym of symbols) {
        const { data: prices } = await supabase
          .from('daily_candles')
          .select('close, ts')
          .eq('symbol', sym)
          .order('ts', { ascending: false })
          .limit(2)

        const { data: scores } = await supabase
          .from('stock_daily_scores')
          .select('combined_score')
          .eq('symbol', sym)
          .order('date', { ascending: false })
          .limit(1)

        const { data: insights } = await supabase
          .from('insights')
          .select('signal_type, insight_types(code)')
          .eq('symbol', sym)
          .order('detected_on', { ascending: false })
          .limit(1)

        const latest = prices?.[0]
        const prev = prices?.[1]
        const change = latest && prev ? ((latest.close - prev.close) / prev.close) * 100 : null
        const insight: any = insights?.[0]

        rows.push({
          symbol: sym,
          exchange: 'NSE',
          score: scores?.[0]?.combined_score ?? null,
          signal: insight?.signal_type ?? null,
          insight_code: insight?.insight_types?.code ?? null,
          price: latest?.close ?? null,
          change_pct: change ? Math.round(change * 100) / 100 : null,
        })
      }
      setStocks(rows)
    } catch (e) {
      console.error('Fetch error:', e)
    } finally {
      setLoading(false)
    }
  }

  const sorted = [...stocks].sort((a, b) => {
    const av = a[sortKey] ?? -999
    const bv = b[sortKey] ?? -999
    if (sortKey === 'symbol') return sortDir === 'asc' ? String(av).localeCompare(String(bv)) : String(bv).localeCompare(String(av))
    return sortDir === 'asc' ? Number(av) - Number(bv) : Number(bv) - Number(av)
  })

  const toggleSort = (key: typeof sortKey) => {
    if (sortKey === key) setSortDir(d => d === 'asc' ? 'desc' : 'asc')
    else { setSortKey(key); setSortDir('desc') }
  }

  const SortHeader = ({ label, k }: { label: string; k: typeof sortKey }) => (
    <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider cursor-pointer hover:text-white select-none"
        onClick={() => toggleSort(k)}>
      {label} {sortKey === k ? (sortDir === 'desc' ? '↓' : '↑') : ''}
    </th>
  )

  if (loading) return <div className="text-center py-20 text-gray-500">Loading scanner data...</div>

  return (
    <div>
      <div className="flex justify-between items-end mb-6">
        <div>
          <h1 className="text-2xl font-bold">Scanner Dashboard</h1>
          <p className="text-sm text-gray-500 mt-1">{stocks.length} stocks with data • Signals from RSI, EMA, Breakout</p>
        </div>
      </div>

      {stocks.length === 0 ? (
        <div className="text-center py-20 bg-surface rounded-lg border border-gray-800">
          <p className="text-gray-500 mb-3">No stock data yet</p>
          <p className="text-sm text-gray-600">Run the sync script or go to <Link href="/admin" className="text-blue-400 hover:underline">Admin</Link> to trigger a backfill</p>
        </div>
      ) : (
        <div className="bg-surface rounded-lg border border-gray-800 overflow-hidden">
          <table className="w-full">
            <thead className="bg-surface-light border-b border-gray-800">
              <tr>
                <SortHeader label="Symbol" k="symbol" />
                <th className="px-4 py-3 text-right text-xs font-medium text-gray-400 uppercase">Price</th>
                <SortHeader label="Change" k="change_pct" />
                <th className="px-4 py-3 text-center text-xs font-medium text-gray-400 uppercase">Signal</th>
                <SortHeader label="Score" k="score" />
                <th className="px-4 py-3 text-center text-xs font-medium text-gray-400 uppercase">Insight</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-800/50">
              {sorted.map(s => (
                <tr key={s.symbol} className="hover:bg-surface-light/50 transition">
                  <td className="px-4 py-3">
                    <Link href={`/stock/${s.symbol}`} className="font-semibold text-blue-400 hover:text-blue-300">
                      {s.symbol}
                    </Link>
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-sm">
                    {s.price ? `₹${s.price.toLocaleString('en-IN', { minimumFractionDigits: 1 })}` : '—'}
                  </td>
                  <td className="px-4 py-3 text-right">
                    {s.change_pct !== null ? (
                      <span className={`inline-flex items-center gap-1 text-sm font-medium ${s.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}>
                        {s.change_pct >= 0 ? <ArrowUpIcon className="w-3 h-3" /> : <ArrowDownIcon className="w-3 h-3" />}
                        {Math.abs(s.change_pct).toFixed(2)}%
                      </span>
                    ) : '—'}
                  </td>
                  <td className="px-4 py-3 text-center">
                    {s.signal ? (
                      <span className={`px-2 py-0.5 rounded text-xs font-bold ${
                        s.signal === 'BUY' ? 'bg-bull/20 text-bull' : s.signal === 'SELL' ? 'bg-bear/20 text-bear' : 'bg-gray-700 text-gray-300'
                      }`}>
                        {s.signal}
                      </span>
                    ) : <span className="text-gray-600 text-xs">—</span>}
                  </td>
                  <td className="px-4 py-3 text-right">
                    {s.score !== null ? (
                      <span className={`font-mono text-sm font-medium ${s.score > 0 ? 'text-bull' : s.score < 0 ? 'text-bear' : 'text-gray-400'}`}>
                        {s.score > 0 ? '+' : ''}{s.score.toFixed(3)}
                      </span>
                    ) : <span className="text-gray-600 text-xs">—</span>}
                  </td>
                  <td className="px-4 py-3 text-center">
                    {s.insight_code ? (
                      <span className="text-xs text-gray-400 bg-gray-800 px-2 py-0.5 rounded">
                        {s.insight_code.replace('_', ' ')}
                      </span>
                    ) : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
