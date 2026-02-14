'use client'

import { useEffect, useRef, useState } from 'react'
import { createChart, IChartApi, ISeriesApi, LineStyle } from 'lightweight-charts'
import { supabase } from '../lib/supabase'

type Horizon = '1D' | '1W' | '1M' | '3M' | '1Y' | '5Y' | 'ALL'
type CandleInterval = '1D' | '1W' | '1M'

const HORIZON_DAYS: Record<Horizon, number> = {
  '1D': 1, '1W': 7, '1M': 30, '3M': 90, '1Y': 365, '5Y': 1825, 'ALL': 99999,
}

function aggregateCandles(candles: any[], interval: CandleInterval) {
  if (interval === '1D') return candles

  const buckets: Record<string, any> = {}
  for (const c of candles) {
    let key: string
    if (interval === '1W') {
      const d = new Date(c.ts)
      const day = d.getDay()
      const monday = new Date(d)
      monday.setDate(d.getDate() - ((day + 6) % 7))
      key = monday.toISOString().slice(0, 10)
    } else {
      key = c.ts.slice(0, 7) + '-01' // month bucket
    }
    if (!buckets[key]) {
      buckets[key] = { ts: key, open: c.open, high: c.high, low: c.low, close: c.close, volume: c.volume }
    } else {
      const b = buckets[key]
      b.high = Math.max(b.high, c.high)
      b.low = Math.min(b.low, c.low)
      b.close = c.close
      b.volume += c.volume
    }
  }
  return Object.values(buckets).sort((a: any, b: any) => a.ts.localeCompare(b.ts))
}

export default function StockChart({ symbol }: { symbol: string }) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const [loading, setLoading] = useState(true)
  const [horizon, setHorizon] = useState<Horizon>('1Y')
  const [interval, setInterval] = useState<CandleInterval>('1D')

  useEffect(() => {
    const container = containerRef.current
    if (!container) return

    if (chartRef.current) { chartRef.current.remove(); chartRef.current = null }

    const raf = requestAnimationFrame(() => {
      const w = container.clientWidth
      const h = Math.max(container.clientHeight, 400)

      const chart = createChart(container, {
        width: w, height: h,
        layout: { background: { color: '#0b1120' }, textColor: '#6b7280', fontSize: 11 },
        grid: { vertLines: { color: '#1e293b22' }, horzLines: { color: '#1e293b44' } },
        crosshair: { mode: 0 },
        rightPriceScale: { borderColor: '#1e293b', scaleMargins: { top: 0.05, bottom: 0.2 } },
        timeScale: { borderColor: '#1e293b', timeVisible: false, minBarSpacing: 4 },
      })
      chartRef.current = chart

      const candleSeries = chart.addCandlestickSeries({
        upColor: '#22c55e', downColor: '#ef4444',
        borderUpColor: '#22c55e', borderDownColor: '#ef4444',
        wickUpColor: '#22c55e99', wickDownColor: '#ef444499',
      })

      const volumeSeries = chart.addHistogramSeries({
        priceFormat: { type: 'volume' }, priceScaleId: 'volume',
      })
      chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } })

      loadData(chart, candleSeries, volumeSeries)

      const ro = new ResizeObserver(() => {
        chart.applyOptions({ width: container.clientWidth, height: Math.max(container.clientHeight, 400) })
      })
      ro.observe(container)
      return () => ro.disconnect()
    })

    return () => { cancelAnimationFrame(raf); if (chartRef.current) { chartRef.current.remove(); chartRef.current = null } }
  }, [symbol, horizon, interval])

  const loadData = async (chart: IChartApi, candleSeries: ISeriesApi<'Candlestick'>, volumeSeries: ISeriesApi<'Histogram'>) => {
    setLoading(true)
    try {
      const limit = HORIZON_DAYS[horizon]
      // Fetch enough raw daily candles for aggregation
      const fetchLimit = interval === '1M' ? limit * 2 : interval === '1W' ? limit * 2 : limit
      const { data: raw } = await supabase.from('daily_candles')
        .select('ts, open, high, low, close, volume')
        .eq('symbol', symbol).order('ts', { ascending: false }).limit(Math.min(fetchLimit, 10000))

      if (!raw?.length) { setLoading(false); return }
      raw.reverse()

      const candles = aggregateCandles(raw, interval)

      candleSeries.setData(candles.map((c: any) => ({ time: c.ts, open: c.open, high: c.high, low: c.low, close: c.close })))
      volumeSeries.setData(candles.map((c: any) => ({ time: c.ts, value: c.volume, color: c.close >= c.open ? '#22c55e18' : '#ef444418' })))

      // 20-period SMA
      if (candles.length >= 20) {
        const sma = chart.addLineSeries({ color: '#f59e0b66', lineWidth: 1, priceLineVisible: false, lastValueVisible: false })
        const data = []
        for (let i = 19; i < candles.length; i++) {
          const avg = candles.slice(i - 19, i + 1).reduce((s: number, c: any) => s + c.close, 0) / 20
          data.push({ time: candles[i].ts, value: Math.round(avg * 100) / 100 })
        }
        sma.setData(data)
      }

      // Signal markers
      const { data: insights } = await supabase.from('insights')
        .select('detected_on, signal_type, price, score, insight_types(code)')
        .eq('symbol', symbol).order('detected_on', { ascending: true })
      if (insights?.length) {
        const validDates = new Set(candles.map((c: any) => c.ts))
        const markers = insights.filter((ins: any) => validDates.has(ins.detected_on)).map((ins: any) => ({
          time: ins.detected_on,
          position: ins.signal_type === 'BUY' ? 'belowBar' as const : 'aboveBar' as const,
          color: ins.signal_type === 'BUY' ? '#22c55e' : '#ef4444',
          shape: ins.signal_type === 'BUY' ? 'arrowUp' as const : 'arrowDown' as const,
          text: ins.insight_types?.code?.replace('_', ' ') || '',
        }))
        if (markers.length) candleSeries.setMarkers(markers)
      }

      // Pattern lines
      const { data: sigs } = await supabase.from('detected_signals')
        .select('extra, signal_type, buy_price, stop_loss, target_price')
        .eq('symbol', symbol).order('detected_on', { ascending: false }).limit(3)
      if (sigs?.length) {
        const last = candles.slice(-60)
        for (const sig of sigs) {
          if (sig.buy_price) addHLine(chart, last, sig.buy_price, '#3b82f6')
          if (sig.target_price) addHLine(chart, last, sig.target_price, '#22c55e')
          if (sig.stop_loss) addHLine(chart, last, sig.stop_loss, '#ef4444')
          const pts = sig.extra?.drawing_points
          if (pts?.length >= 2) {
            const line = chart.addLineSeries({ color: sig.signal_type === 'BUY' ? '#f59e0b' : '#a855f7', lineWidth: 2, priceLineVisible: false, lastValueVisible: false })
            line.setData(pts.map((p: any) => ({ time: p.date, value: p.price })))
          }
        }
      }

      chart.timeScale().fitContent()
    } catch (e) {
      console.error('Chart error:', e)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="relative w-full h-full flex flex-col">
      {/* Toolbar */}
      <div className="flex items-center gap-4 px-2 py-1.5 border-b border-gray-800/50">
        <div className="flex gap-0.5 text-[11px]">
          {(['1W', '1M', '3M', '1Y', '5Y', 'ALL'] as Horizon[]).map(h => (
            <button key={h} onClick={() => setHorizon(h)}
              className={`px-2 py-0.5 rounded transition ${horizon === h ? 'bg-gray-700 text-white' : 'text-gray-500 hover:text-gray-300'}`}>
              {h}
            </button>
          ))}
        </div>
        <div className="w-px h-4 bg-gray-800" />
        <div className="flex gap-0.5 text-[11px]">
          {(['1D', '1W', '1M'] as CandleInterval[]).map(i => (
            <button key={i} onClick={() => setInterval(i)}
              className={`px-2 py-0.5 rounded transition ${interval === i ? 'bg-blue-600/30 text-blue-400' : 'text-gray-500 hover:text-gray-300'}`}>
              {i === '1D' ? 'Daily' : i === '1W' ? 'Weekly' : 'Monthly'}
            </button>
          ))}
        </div>
      </div>

      {/* Chart */}
      <div className="flex-1 min-h-0 relative">
        {loading && (
          <div className="absolute inset-0 flex items-center justify-center bg-[#0b1120]/80 z-10">
            <span className="text-gray-500 text-sm">Loading...</span>
          </div>
        )}
        <div ref={containerRef} className="w-full h-full" />
      </div>
    </div>
  )
}

function addHLine(chart: IChartApi, candles: any[], price: number, color: string) {
  const line = chart.addLineSeries({ color, lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false })
  line.setData(candles.map((c: any) => ({ time: c.ts, value: price })))
}
