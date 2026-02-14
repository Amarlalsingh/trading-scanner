'use client'

import { useState, useEffect, useCallback, useRef } from 'react'
import { supabase } from './lib/supabase'
import StockChart from './components/StockChart'
import { ArrowUpIcon, ArrowDownIcon, StarIcon } from '@heroicons/react/24/solid'
import { StarIcon as StarOutline } from '@heroicons/react/24/outline'

interface StockRow {
  symbol: string
  score: number | null
  signal: string | null
  insight_code: string | null
  price: number | null
  change_pct: number | null
}

interface SignalDetail {
  pattern: string
  signal_type: string
  buy_price: number | null
  stop_loss: number | null
  target_price: number | null
  risk_reward: number | null
  detected_on: string
  extra: any
}

function useWatchlist() {
  const [list, setList] = useState<string[]>([])
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    supabase.from('watchlist').select('symbol').then(({ data }) => {
      setList(data?.map(r => r.symbol) || [])
      setLoaded(true)
    })
  }, [])

  const toggle = useCallback(async (sym: string) => {
    setList(prev => {
      const has = prev.includes(sym)
      if (has) {
        supabase.from('watchlist').delete().eq('symbol', sym).then()
        return prev.filter(s => s !== sym)
      } else {
        supabase.from('watchlist').upsert({ symbol: sym }).then()
        return [...prev, sym]
      }
    })
  }, [])

  return { list, toggle, has: (s: string) => list.includes(s), loaded }
}

export default function Dashboard() {
  const [stocks, setStocks] = useState<StockRow[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [signals, setSignals] = useState<SignalDetail[]>([])
  const [loading, setLoading] = useState(true)
  const [filter, setFilter] = useState<'WATCHLIST' | 'ALL' | 'BUY' | 'SELL'>('WATCHLIST')
  const [sortBy, setSortBy] = useState<'score' | 'change_pct' | 'symbol'>('score')
  const [search, setSearch] = useState('')
  const [panelOpen, setPanelOpen] = useState(true)
  const [sidebarW, setSidebarW] = useState(288) // 18rem = 288px
  const dragging = useRef(false)
  const watchlist = useWatchlist()

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!dragging.current) return
      setSidebarW(Math.min(Math.max(e.clientX, 200), 500))
    }
    const onUp = () => { dragging.current = false; document.body.style.cursor = '' }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
    return () => { window.removeEventListener('mousemove', onMove); window.removeEventListener('mouseup', onUp) }
  }, [])

  useEffect(() => { fetchStocks() }, [])

  useEffect(() => {
    if (selected) fetchSignals(selected)
  }, [selected])

  // Fetch symbols that have recent signals (last 30 days)
  const getSignalSymbols = async () => {
    const since = new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 10)

    const [{ data: ins }, { data: sigs }] = await Promise.all([
      supabase.from('insights').select('symbol, signal_type').gte('detected_on', since),
      supabase.from('detected_signals').select('symbol, signal_type').gte('detected_on', since),
    ])

    const symbols = new Map<string, string>() // symbol -> signal_type
    for (const r of ins || []) if (!symbols.has(r.symbol)) symbols.set(r.symbol, r.signal_type)
    for (const r of sigs || []) if (!symbols.has(r.symbol)) symbols.set(r.symbol, r.signal_type)
    return symbols
  }

  const fetchStocks = async () => {
    try {
      const { data: wl } = await supabase.from('watchlist').select('symbol')
      const wlSymbols = wl?.map(r => r.symbol) || []
      if (wlSymbols.length) {
        const rows = await fetchStockRows(wlSymbols)
        setStocks(rows)
        if (rows.length && !selected) setSelected(rows[0].symbol)
      }
    } catch (e) { console.error(e) }
    finally { setLoading(false) }
  }

  const [signalStocksLoaded, setSignalStocksLoaded] = useState(false)
  const [signalLoading, setSignalLoading] = useState(false)

  useEffect(() => {
    if (filter !== 'WATCHLIST' && !signalStocksLoaded && !signalLoading) {
      loadSignalStocks()
    }
  }, [filter])

  const loadSignalStocks = async () => {
    setSignalLoading(true)
    try {
      const signalMap = await getSignalSymbols()
      const newSyms = Array.from(signalMap.keys()).filter(s => !stocks.find(st => st.symbol === s))
      if (newSyms.length) {
        const rows = await fetchStockRows(newSyms)
        // Only keep rows that actually have a signal from the map
        for (const row of rows) {
          if (!row.signal) row.signal = signalMap.get(row.symbol) ?? null
        }
        setStocks(prev => [...prev, ...rows.filter(r => r.signal)])
      }
      setSignalStocksLoaded(true)
    } catch (e) { console.error(e) }
    finally { setSignalLoading(false) }
  }

  const fetchStockRows = async (symbols: string[]): Promise<StockRow[]> => {
    if (!symbols.length) return []

    // Fetch latest 2 candles for each symbol in one query using .in()
    const { data: candles } = await supabase.from('daily_candles')
      .select('symbol, ts, close')
      .in('symbol', symbols)
      .order('ts', { ascending: false })
      .limit(symbols.length * 2)

    const bySymbol = new Map<string, any[]>()
    for (const c of candles || []) {
      const arr = bySymbol.get(c.symbol) || []
      if (arr.length < 2) arr.push(c)
      bySymbol.set(c.symbol, arr)
    }

    const { data: scores } = await supabase.from('stock_daily_scores')
      .select('symbol, combined_score')
      .in('symbol', symbols)
      .order('date', { ascending: false })
      .limit(symbols.length)

    const scoreMap = new Map<string, number>()
    for (const s of scores || []) {
      if (!scoreMap.has(s.symbol)) scoreMap.set(s.symbol, s.combined_score)
    }

    const [{ data: insights }, { data: detectedSigs }] = await Promise.all([
      supabase.from('insights')
        .select('symbol, signal_type, insight_types(code)')
        .in('symbol', symbols)
        .order('detected_on', { ascending: false })
        .limit(symbols.length),
      supabase.from('detected_signals')
        .select('symbol, signal_type, pattern')
        .in('symbol', symbols)
        .order('detected_on', { ascending: false })
        .limit(symbols.length),
    ])

    const insightMap = new Map<string, any>()
    for (const i of insights || []) {
      if (!insightMap.has(i.symbol)) insightMap.set(i.symbol, i)
    }
    const sigMap = new Map<string, any>()
    for (const s of detectedSigs || []) {
      if (!sigMap.has(s.symbol)) sigMap.set(s.symbol, s)
    }

    const rows: StockRow[] = []
    bySymbol.forEach((cndls, sym) => {
      const latest = cndls[0]
      const prev = cndls[1]
      const change = latest && prev ? ((latest.close - prev.close) / prev.close) * 100 : null
      const ins: any = insightMap.get(sym)
      const sig: any = sigMap.get(sym)
      rows.push({
        symbol: sym,
        score: scoreMap.get(sym) ?? null,
        signal: ins?.signal_type ?? sig?.signal_type ?? null,
        insight_code: ins?.insight_types?.code ?? sig?.pattern ?? null,
        price: latest?.close ?? null,
        change_pct: change ? Math.round(change * 100) / 100 : null,
      })
    })
    return rows
  }

  const fetchSignals = async (sym: string) => {
    const { data } = await supabase.from('detected_signals')
      .select('*').eq('symbol', sym).order('detected_on', { ascending: false }).limit(5)
    setSignals(data || [])
  }

  // Filter + sort
  const filtered = stocks
    .filter(s => {
      if (filter === 'WATCHLIST') return watchlist.has(s.symbol)
      if (filter === 'BUY') return s.signal === 'BUY'
      if (filter === 'SELL') return s.signal === 'SELL'
      return s.signal !== null // ALL = stocks with any signal
    })
    .filter(s => !search || s.symbol.toLowerCase().includes(search.toLowerCase()))

  const sortFn = (a: StockRow, b: StockRow) => {
    if (sortBy === 'symbol') return a.symbol.localeCompare(b.symbol)
    const av = a[sortBy] ?? -999
    const bv = b[sortBy] ?? -999
    return Number(bv) - Number(av)
  }

  const sorted = filtered.sort(sortFn)

  const selectedStock = stocks.find(s => s.symbol === selected)

  if (loading) return <div className="flex items-center justify-center h-[80vh] text-gray-500">Loading scanner...</div>

  return (
    <div className="flex h-[calc(100vh-60px)] overflow-hidden relative">
      {/* Mobile toggle */}
      <button
        onClick={() => setPanelOpen(p => !p)}
        className="md:hidden fixed bottom-4 left-4 z-50 bg-blue-600 text-white w-10 h-10 rounded-full flex items-center justify-center shadow-lg"
      >
        {panelOpen ? '✕' : '☰'}
      </button>

      {/* Left panel — stock list */}
      <div
        style={{ width: sidebarW }}
        className={`${panelOpen ? 'translate-x-0' : '-translate-x-full'} md:translate-x-0 transition-transform duration-200 fixed md:static inset-y-[52px] left-0 z-40 flex-shrink-0 border-r border-gray-800 flex flex-col bg-gray-900`}
      >
        {/* Resize handle */}
        <div
          onMouseDown={() => { dragging.current = true; document.body.style.cursor = 'col-resize' }}
          className="hidden md:block absolute top-0 right-0 w-1 h-full cursor-col-resize hover:bg-blue-500/40 active:bg-blue-500/60 z-50"
        />
        {/* Filters */}
        <div className="p-3 border-b border-gray-800 space-y-2">
          <input
            value={search} onChange={e => setSearch(e.target.value)}
            placeholder="Search symbol..."
            className="w-full bg-gray-800 border border-gray-700 rounded px-2.5 py-1.5 text-sm placeholder-gray-500 focus:outline-none focus:border-gray-500"
          />
          <div className="flex gap-2">
            <select value={filter} onChange={e => setFilter(e.target.value as any)}
              className="flex-1 bg-gray-800 border border-gray-700 rounded px-2 py-1 text-xs text-gray-300 focus:outline-none focus:border-gray-500">
              <option value="WATCHLIST">★ Watchlist</option>
              <option value="ALL">All</option>
              <option value="BUY">Buy</option>
              <option value="SELL">Sell</option>
            </select>
          </div>
          <div className="flex gap-1">
            {([['score', 'Score'], ['change_pct', 'Change'], ['symbol', 'A-Z']] as const).map(([k, label]) => (
              <button key={k} onClick={() => setSortBy(k as any)}
                className={`flex-1 text-[10px] py-0.5 rounded transition ${sortBy === k ? 'bg-gray-700 text-white' : 'text-gray-600 hover:text-gray-400'}`}>
                {label}
              </button>
            ))}
          </div>
        </div>

        {/* Stock list */}
        <div className="flex-1 overflow-y-auto">
          <div className="px-3 py-1.5 text-[10px] font-medium text-gray-600 uppercase tracking-wider">
            {filter === 'WATCHLIST' ? '★ Watchlist' : filter} ({sorted.length})
            {signalLoading && <span className="ml-2 text-blue-400">loading...</span>}
          </div>
          {sorted.map(s => (
            <StockListItem key={s.symbol} stock={s} selected={selected === s.symbol}
              onSelect={(sym) => { setSelected(sym); setPanelOpen(false) }} watched={watchlist.has(s.symbol)} onToggleWatch={watchlist.toggle} />
          ))}
          {sorted.length === 0 && (
            <div className="text-center py-8 text-gray-600 text-sm">
              {filter === 'WATCHLIST' ? 'No stocks in watchlist — star some stocks first' : 'No stocks match filters'}
            </div>
          )}
        </div>
      </div>

      {/* Right panel — chart + details */}
      <div className="flex-1 flex flex-col overflow-hidden md:ml-0">
        {selected ? (
          <>
            {/* Header */}
            <div className="flex items-center gap-4 px-4 py-3 border-b border-gray-800 bg-gray-900/50">
              <button onClick={() => watchlist.toggle(selected)} className="text-yellow-500/60 hover:text-yellow-500 transition">
                {watchlist.has(selected) ? <StarIcon className="w-5 h-5 text-yellow-500" /> : <StarOutline className="w-5 h-5" />}
              </button>
              <h2 className="text-lg font-bold">{selected}</h2>
              {selectedStock && (
                <>
                  <span className="font-mono text-lg">
                    ₹{selectedStock.price?.toLocaleString('en-IN', { minimumFractionDigits: 1 })}
                  </span>
                  {selectedStock.change_pct !== null && (
                    <span className={`flex items-center gap-1 text-sm font-medium ${selectedStock.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}>
                      {selectedStock.change_pct >= 0 ? <ArrowUpIcon className="w-3 h-3" /> : <ArrowDownIcon className="w-3 h-3" />}
                      {Math.abs(selectedStock.change_pct).toFixed(2)}%
                    </span>
                  )}
                  {selectedStock.signal && (
                    <span className={`px-2 py-0.5 rounded text-xs font-bold ${
                      selectedStock.signal === 'BUY' ? 'bg-bull/20 text-bull' : 'bg-bear/20 text-bear'
                    }`}>{selectedStock.signal}</span>
                  )}
                  {selectedStock.score !== null && (
                    <span className={`font-mono text-sm ${selectedStock.score > 0 ? 'text-bull' : selectedStock.score < 0 ? 'text-bear' : 'text-gray-400'}`}>
                      Score: {selectedStock.score > 0 ? '+' : ''}{selectedStock.score.toFixed(3)}
                    </span>
                  )}
                </>
              )}
            </div>

            {/* Chart */}
            <div className="flex-1 min-h-0 p-2" style={{ minHeight: '400px' }}>
              <StockChart symbol={selected} />
            </div>

            {/* Signal details */}
            {signals.length > 0 && (
              <div className="border-t border-gray-800 px-4 py-3 bg-gray-900/50">
                <div className="flex gap-6 text-sm overflow-x-auto">
                  {signals.map((sig, i) => (
                    <div key={i} className="flex-shrink-0 flex items-center gap-3">
                      <span className={`px-1.5 py-0.5 rounded text-xs font-bold ${
                        sig.signal_type === 'BUY' ? 'bg-bull/20 text-bull' : 'bg-bear/20 text-bear'
                      }`}>{sig.signal_type}</span>
                      <span className="text-gray-400">{sig.pattern}</span>
                      {sig.buy_price && <span className="text-gray-300">Entry ₹{sig.buy_price}</span>}
                      {sig.target_price && <span className="text-bull">Target ₹{sig.target_price}</span>}
                      {sig.stop_loss && <span className="text-bear">SL ₹{sig.stop_loss}</span>}
                      {sig.risk_reward && <span className="text-gray-500">R:R {sig.risk_reward.toFixed(1)}</span>}
                      <span className="text-gray-600 text-xs">{sig.detected_on}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </>
        ) : (
          <div className="flex-1 flex items-center justify-center text-gray-600">
            Select a stock from the list
          </div>
        )}
      </div>
    </div>
  )
}

function StockListItem({ stock, selected, onSelect, watched, onToggleWatch }: {
  stock: StockRow; selected: boolean; onSelect: (s: string) => void
  watched: boolean; onToggleWatch: (s: string) => void
}) {
  return (
    <div
      onClick={() => onSelect(stock.symbol)}
      className={`flex items-center gap-2 px-3 py-2.5 cursor-pointer border-l-2 transition ${
        selected ? 'bg-gray-800/80 border-blue-500' : 'border-transparent hover:bg-gray-800/40'
      }`}
    >
      <button onClick={e => { e.stopPropagation(); onToggleWatch(stock.symbol) }}
        className="text-yellow-500/40 hover:text-yellow-500 transition flex-shrink-0">
        {watched ? <StarIcon className="w-3.5 h-3.5 text-yellow-500" /> : <StarOutline className="w-3.5 h-3.5" />}
      </button>

      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-sm truncate">{stock.symbol}</span>
          {stock.signal && (
            <span className={`w-1.5 h-1.5 rounded-full flex-shrink-0 ${
              stock.signal === 'BUY' ? 'bg-bull' : 'bg-bear'
            }`} />
          )}
        </div>
        <div className="flex items-center gap-2 text-xs text-gray-500">
          {stock.price && <span className="font-mono">₹{stock.price.toLocaleString('en-IN', { maximumFractionDigits: 0 })}</span>}
          {stock.change_pct !== null && (
            <span className={stock.change_pct >= 0 ? 'text-bull/70' : 'text-bear/70'}>
              {stock.change_pct >= 0 ? '+' : ''}{stock.change_pct.toFixed(1)}%
            </span>
          )}
        </div>
      </div>

      {stock.score !== null && (
        <span className={`text-xs font-mono flex-shrink-0 ${stock.score > 0 ? 'text-bull/80' : stock.score < 0 ? 'text-bear/80' : 'text-gray-600'}`}>
          {stock.score > 0 ? '+' : ''}{stock.score.toFixed(2)}
        </span>
      )}
    </div>
  )
}
