'use client'

import { useState, useEffect } from 'react'
import { useParams } from 'next/navigation'
import StockChart from '../../components/StockChart'
import { supabase } from '../../lib/supabase'
import { ArrowUpIcon, ArrowDownIcon } from '@heroicons/react/24/solid'
import Link from 'next/link'

interface Insight {
  id: number
  signal_type: string
  pattern: string
  confidence: number
  buy_price: number | null
  stop_loss: number | null
  target_price: number | null
  risk_reward: number | null
  detected_on: string
  confirmations: any
}

export default function StockDetail() {
  const params = useParams()
  const symbol = params.symbol as string
  const [insights, setInsights] = useState<Insight[]>([])
  const [quote, setQuote] = useState<any>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!symbol) return
    Promise.all([fetchInsights(), fetchQuote()]).finally(() => setLoading(false))
  }, [symbol])

  const fetchInsights = async () => {
    const { data } = await supabase
      .from('signals')
      .select('*')
      .eq('symbol', symbol)
      .order('detected_on', { ascending: false })
      .limit(20)
    setInsights(data || [])
  }

  const fetchQuote = async () => {
    const { data } = await supabase
      .from('daily_candles')
      .select('*')
      .eq('symbol', symbol)
      .order('ts', { ascending: false })
      .limit(2)
    if (data?.length) {
      const latest = data[0]
      const prev = data[1] || latest
      const change = latest.close - prev.close
      const pct = prev.close ? (change / prev.close) * 100 : 0
      setQuote({ ...latest, change, change_pct: pct })
    }
  }

  return (
    <div>
      {/* Header */}
      <div className="flex items-center gap-4 mb-6">
        <Link href="/" className="text-gray-500 hover:text-white text-sm">← Back</Link>
        <div className="flex-1">
          <h1 className="text-2xl font-bold">{symbol}</h1>
          {quote && (
            <div className="flex items-center gap-4 mt-1">
              <span className="text-xl font-mono">₹{quote.close?.toLocaleString('en-IN', { minimumFractionDigits: 1 })}</span>
              <span className={`flex items-center gap-1 text-sm font-medium ${quote.change >= 0 ? 'text-bull' : 'text-bear'}`}>
                {quote.change >= 0 ? <ArrowUpIcon className="w-3 h-3" /> : <ArrowDownIcon className="w-3 h-3" />}
                {quote.change >= 0 ? '+' : ''}{quote.change?.toFixed(2)} ({quote.change_pct?.toFixed(2)}%)
              </span>
              <span className="text-xs text-gray-500">{quote.ts}</span>
            </div>
          )}
        </div>
      </div>

      {/* Chart */}
      <div className="bg-surface rounded-lg border border-gray-800 p-4 mb-6">
        <StockChart symbol={symbol} />
      </div>

      {/* Insights */}
      <div className="bg-surface rounded-lg border border-gray-800 p-4">
        <h2 className="text-lg font-semibold mb-4">Signals</h2>
        {insights.length === 0 ? (
          <p className="text-gray-500 text-sm py-4">No signals detected for this stock</p>
        ) : (
          <div className="space-y-3">
            {insights.map(ins => (
              <div key={ins.id} className="flex items-center gap-4 p-3 rounded-lg bg-surface-light border border-gray-800/50">
                <span className={`px-2 py-0.5 rounded text-xs font-bold ${
                  ins.signal_type === 'BUY' ? 'bg-bull/20 text-bull' : 'bg-bear/20 text-bear'
                }`}>
                  {ins.signal_type}
                </span>
                <div className="flex-1">
                  <span className="text-sm font-medium">{ins.pattern}</span>
                  {(ins as any).drawing?.status && (
                    <span className={`ml-2 px-1.5 py-0.5 rounded text-[10px] font-bold ${
                      (ins as any).drawing.status === 'BREAKOUT' ? 'bg-bull/20 text-bull' :
                      (ins as any).drawing.status === 'NEAR_BREAKOUT' ? 'bg-yellow-500/20 text-yellow-400' :
                      'bg-gray-700 text-gray-400'
                    }`}>{(ins as any).drawing.status.replace('_', ' ')}</span>
                  )}
                </div>
                {ins.buy_price && <span className="font-mono text-sm">₹{ins.buy_price.toFixed(1)}</span>}
                {ins.risk_reward && <span className="text-xs text-gray-400">R:R {ins.risk_reward.toFixed(1)}</span>}
                <span className={`font-mono text-sm ${ins.confidence > 0.5 ? 'text-bull' : 'text-gray-400'}`}>
                  {(ins.confidence * 100).toFixed(0)}%
                </span>
                <span className="text-xs text-gray-500">{ins.detected_on}</span>
                {ins.confirmations && Object.keys(ins.confirmations).length > 0 && (
                  <details className="text-xs">
                    <summary className="text-gray-500 cursor-pointer">details</summary>
                    <pre className="mt-1 text-gray-400 bg-gray-900 p-2 rounded text-[10px]">
                      {JSON.stringify(ins.confirmations, null, 2)}
                    </pre>
                  </details>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
