'use client'

import { useState, useEffect } from 'react'
import Link from 'next/link'
import { supabase } from '../lib/supabase'

export default function Admin() {
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const [symbols, setSymbols] = useState('')
  const [watchlistInput, setWatchlistInput] = useState('')
  const [stats, setStats] = useState<any>(null)
  const [watchlist, setWatchlist] = useState<string[]>([])

  const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'https://trading-scanner-api.onrender.com'

  useEffect(() => { fetchStats(); fetchWatchlist() }, [])

  const fetchStats = async () => {
    const [candles, scores, insights, signals, screened] = await Promise.all([
      supabase.from('daily_candles').select('symbol', { count: 'exact', head: true }),
      supabase.from('stock_daily_scores').select('symbol', { count: 'exact', head: true }),
      supabase.from('insights').select('symbol', { count: 'exact', head: true }),
      supabase.from('detected_signals').select('symbol', { count: 'exact', head: true }),
      supabase.from('screened_stocks').select('symbol', { count: 'exact', head: true }),
    ])
    // Get latest candle date
    const { data: latest } = await supabase.from('daily_candles')
      .select('ts').order('ts', { ascending: false }).limit(1)

    setStats({
      candle_rows: candles.count,
      scores: scores.count,
      insights: insights.count,
      signals: signals.count,
      screened: screened.count,
      last_sync: latest?.[0]?.ts || 'Never',
    })
  }

  const fetchWatchlist = async () => {
    const { data } = await supabase.from('watchlist').select('symbol').order('added_at', { ascending: false })
    setWatchlist(data?.map(r => r.symbol) || [])
  }

  const callApi = async (endpoint: string, method = 'POST') => {
    setLoading(true); setMessage('')
    try {
      const res = await fetch(`${apiUrl}${endpoint}`, { method })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed')
      setMessage(`✅ ${JSON.stringify(data, null, 2)}`)
      fetchStats()
    } catch (e: any) {
      setMessage(`❌ ${e.message}`)
    } finally { setLoading(false) }
  }

  const addToWatchlist = async () => {
    const syms = watchlistInput.split(',').map(s => s.trim().toUpperCase()).filter(Boolean)
    if (!syms.length) return
    await supabase.from('watchlist').upsert(syms.map(s => ({ symbol: s })))
    setWatchlistInput('')
    fetchWatchlist()
  }

  const removeFromWatchlist = async (sym: string) => {
    await supabase.from('watchlist').delete().eq('symbol', sym)
    fetchWatchlist()
  }

  return (
    <div className="max-w-2xl mx-auto p-4">
      <div className="flex items-center gap-4 mb-6">
        <Link href="/" className="text-gray-500 hover:text-white text-sm">← Back</Link>
        <h1 className="text-2xl font-bold">Admin Panel</h1>
      </div>

      <div className="space-y-4">
        {/* Stats */}
        {stats && (
          <div className="bg-surface rounded-lg border border-gray-800 p-4">
            <h2 className="font-semibold mb-3">📊 Database Stats</h2>
            <div className="grid grid-cols-3 gap-3 text-sm">
              <div className="bg-gray-800/50 rounded p-2">
                <div className="text-gray-500 text-xs">Last Sync</div>
                <div className="font-mono">{stats.last_sync}</div>
              </div>
              <div className="bg-gray-800/50 rounded p-2">
                <div className="text-gray-500 text-xs">Stocks with Data</div>
                <div className="font-mono">{stats.screened?.toLocaleString()}</div>
              </div>
              <div className="bg-gray-800/50 rounded p-2">
                <div className="text-gray-500 text-xs">Candle Rows</div>
                <div className="font-mono">{stats.candle_rows?.toLocaleString()}</div>
              </div>
              <div className="bg-gray-800/50 rounded p-2">
                <div className="text-gray-500 text-xs">Insights</div>
                <div className="font-mono">{stats.insights}</div>
              </div>
              <div className="bg-gray-800/50 rounded p-2">
                <div className="text-gray-500 text-xs">Patterns</div>
                <div className="font-mono">{stats.signals}</div>
              </div>
              <div className="bg-gray-800/50 rounded p-2">
                <div className="text-gray-500 text-xs">Scores</div>
                <div className="font-mono">{stats.scores}</div>
              </div>
            </div>
          </div>
        )}

        {/* Scanner */}
        <div className="bg-surface rounded-lg border border-gray-800 p-4 space-y-3">
          <h2 className="font-semibold">🔍 Run Scanner</h2>
          <p className="text-xs text-gray-500">Runs RSI, EMA, Breakout indicators + chart pattern detection on stocks in Supabase.</p>
          <input value={symbols} onChange={e => setSymbols(e.target.value)}
            className="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-sm font-mono"
            placeholder="Leave empty to scan all stocks with data" />
          <div className="flex gap-2">
            <button disabled={loading}
              onClick={() => callApi(`/api/run_scanner${symbols ? `?symbols=${symbols}` : ''}`)}
              className="flex-1 bg-purple-600 hover:bg-purple-700 disabled:bg-gray-700 text-white px-4 py-2 rounded text-sm transition">
              {loading ? 'Running...' : symbols ? 'Scan Selected' : 'Scan All Stocks'}
            </button>
            <button disabled={loading} onClick={() => callApi('/health', 'GET')}
              className="bg-gray-700 hover:bg-gray-600 disabled:bg-gray-800 text-white px-4 py-2 rounded text-sm transition">
              ❤️
            </button>
          </div>
        </div>

        {/* Watchlist Manager */}
        <div className="bg-surface rounded-lg border border-gray-800 p-4 space-y-3">
          <h2 className="font-semibold">★ Watchlist ({watchlist.length})</h2>
          <div className="flex gap-2">
            <input value={watchlistInput} onChange={e => setWatchlistInput(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && addToWatchlist()}
              className="flex-1 bg-gray-900 border border-gray-700 rounded px-3 py-2 text-sm font-mono"
              placeholder="HDFCBANK, SBIN, ITC" />
            <button onClick={addToWatchlist}
              className="bg-yellow-600 hover:bg-yellow-700 text-white px-4 py-2 rounded text-sm transition">
              Add
            </button>
          </div>
          {watchlist.length > 0 && (
            <div className="flex flex-wrap gap-1.5 max-h-48 overflow-y-auto">
              {watchlist.map(sym => (
                <span key={sym} className="inline-flex items-center gap-1 bg-gray-800 text-gray-300 text-xs px-2 py-1 rounded">
                  {sym}
                  <button onClick={() => removeFromWatchlist(sym)} className="text-gray-500 hover:text-red-400 ml-0.5">×</button>
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Output */}
        {message && (
          <pre className={`p-4 rounded-lg text-xs font-mono whitespace-pre-wrap max-h-64 overflow-y-auto ${
            message.startsWith('✅') ? 'bg-bull/10 text-bull border border-bull/20' : 'bg-bear/10 text-bear border border-bear/20'
          }`}>{message}</pre>
        )}
      </div>
    </div>
  )
}
