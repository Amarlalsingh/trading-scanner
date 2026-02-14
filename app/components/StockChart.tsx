'use client'

import { useEffect, useRef, useState } from 'react'
import { createChart, IChartApi, ISeriesApi, LineStyle } from 'lightweight-charts'
import { supabase } from '../lib/supabase'

type Horizon = '1W' | '1M' | '3M' | '1Y' | '5Y' | 'ALL'
type CandleInterval = '1D' | '1W' | '1M'

const HORIZON_DAYS: Record<Horizon, number> = {
  '1W': 7, '1M': 30, '3M': 90, '1Y': 365, '5Y': 1825, 'ALL': 50000,
}

function aggregateCandles(candles: any[], interval: CandleInterval) {
  if (interval === '1D') return candles
  const buckets = new Map<string, any>()
  for (const c of candles) {
    let key: string
    if (interval === '1W') {
      const d = new Date(c.ts + 'T00:00:00')
      const day = d.getDay()
      const mon = new Date(d)
      mon.setDate(d.getDate() - ((day + 6) % 7))
      key = mon.toISOString().slice(0, 10)
    } else {
      key = c.ts.slice(0, 7) + '-01'
    }
    const existing = buckets.get(key)
    if (!existing) {
      buckets.set(key, { ts: key, open: c.open, high: c.high, low: c.low, close: c.close, volume: c.volume })
    } else {
      existing.high = Math.max(existing.high, c.high)
      existing.low = Math.min(existing.low, c.low)
      existing.close = c.close
      existing.volume += c.volume
    }
  }
  return Array.from(buckets.values())
}

async function fetchAllCandles(symbol: string, maxRows: number) {
  // Supabase caps at 1000 per request, so paginate
  const all: any[] = []
  const pageSize = 1000
  let fetched = 0
  while (fetched < maxRows) {
    const limit = Math.min(pageSize, maxRows - fetched)
    const { data } = await supabase.from('daily_candles')
      .select('ts, open, high, low, close, volume')
      .eq('symbol', symbol)
      .order('ts', { ascending: false })
      .range(fetched, fetched + limit - 1)
    if (!data?.length) break
    all.push(...data)
    fetched += data.length
    if (data.length < limit) break
  }
  all.reverse()
  return all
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
      const chart = createChart(container, {
        width: container.clientWidth,
        height: Math.max(container.clientHeight, 400),
        layout: { background: { color: '#0b1120' }, textColor: '#6b7280', fontSize: 11 },
        grid: { vertLines: { color: '#1e293b22' }, horzLines: { color: '#1e293b44' } },
        crosshair: { mode: 0 },
        rightPriceScale: { borderColor: '#1e293b', scaleMargins: { top: 0.05, bottom: 0.2 } },
        timeScale: { borderColor: '#1e293b', timeVisible: false, minBarSpacing: 4 },
      })
      chartRef.current = chart

      const cs = chart.addCandlestickSeries({
        upColor: '#22c55e', downColor: '#ef4444',
        borderUpColor: '#22c55e', borderDownColor: '#ef4444',
        wickUpColor: '#22c55e99', wickDownColor: '#ef444499',
      })
      const vs = chart.addHistogramSeries({ priceFormat: { type: 'volume' }, priceScaleId: 'volume' })
      chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } })

      loadData(chart, cs, vs)

      const ro = new ResizeObserver(() => {
        chart.applyOptions({ width: container.clientWidth, height: Math.max(container.clientHeight, 400) })
      })
      ro.observe(container)
      return () => ro.disconnect()
    })

    return () => { cancelAnimationFrame(raf); if (chartRef.current) { chartRef.current.remove(); chartRef.current = null } }
  }, [symbol, horizon, interval])

  const loadData = async (chart: IChartApi, cs: ISeriesApi<'Candlestick'>, vs: ISeriesApi<'Histogram'>) => {
    setLoading(true)
    try {
      const raw = await fetchAllCandles(symbol, HORIZON_DAYS[horizon])
      if (!raw.length) { setLoading(false); return }

      const candles = aggregateCandles(raw, interval)

      cs.setData(candles.map((c: any) => ({ time: c.ts, open: c.open, high: c.high, low: c.low, close: c.close })))
      vs.setData(candles.map((c: any) => ({ time: c.ts, value: c.volume, color: c.close >= c.open ? '#22c55e18' : '#ef444418' })))

      // 20-period SMA
      if (candles.length >= 20) {
        const sma = chart.addLineSeries({ color: '#f59e0b66', lineWidth: 1, priceLineVisible: false, lastValueVisible: false })
        const d = []
        for (let i = 19; i < candles.length; i++) {
          const avg = candles.slice(i - 19, i + 1).reduce((s: number, c: any) => s + c.close, 0) / 20
          d.push({ time: candles[i].ts, value: Math.round(avg * 100) / 100 })
        }
        sma.setData(d)
      }

      // Signal markers
      const { data: insights } = await supabase.from('insights')
        .select('detected_on, signal_type, insight_types(code)')
        .eq('symbol', symbol).order('detected_on', { ascending: true })
      if (insights?.length) {
        const dates = new Set(candles.map((c: any) => c.ts))
        const m = insights.filter((i: any) => dates.has(i.detected_on)).map((i: any) => ({
          time: i.detected_on,
          position: i.signal_type === 'BUY' ? 'belowBar' as const : 'aboveBar' as const,
          color: i.signal_type === 'BUY' ? '#22c55e' : '#ef4444',
          shape: i.signal_type === 'BUY' ? 'arrowUp' as const : 'arrowDown' as const,
          text: i.insight_types?.code?.replace('_', ' ') || '',
        }))
        if (m.length) cs.setMarkers(m)
      }

      // Pattern lines
      const { data: sigs } = await supabase.from('detected_signals')
        .select('extra, signal_type, buy_price, stop_loss, target_price')
        .eq('symbol', symbol).order('detected_on', { ascending: false }).limit(3)
      if (sigs?.length) {
        const tail = candles.slice(-60)
        for (const s of sigs) {
          if (s.buy_price) addHL(chart, tail, s.buy_price, '#3b82f6')
          if (s.target_price) addHL(chart, tail, s.target_price, '#22c55e')
          if (s.stop_loss) addHL(chart, tail, s.stop_loss, '#ef4444')
          const pts = s.extra?.drawing_points
          if (pts?.length >= 2) {
            const l = chart.addLineSeries({ color: s.signal_type === 'BUY' ? '#f59e0b' : '#a855f7', lineWidth: 2, priceLineVisible: false, lastValueVisible: false })
            l.setData(pts.map((p: any) => ({ time: p.date, value: p.price })))
          }
        }
      }

      chart.timeScale().fitContent()
    } catch (e) { console.error(e) }
    finally { setLoading(false) }
  }

  return (
    <div className="relative w-full h-full flex flex-col">
      <div className="flex items-center gap-4 px-2 py-1.5 border-b border-gray-800/50 flex-shrink-0">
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
      <div className="flex-1 min-h-0 relative">
        {loading && <div className="absolute inset-0 flex items-center justify-center bg-[#0b1120]/80 z-10"><span className="text-gray-500 text-sm">Loading...</span></div>}
        <div ref={containerRef} className="w-full h-full" />
      </div>
    </div>
  )
}

function addHL(chart: IChartApi, candles: any[], price: number, color: string) {
  const l = chart.addLineSeries({ color, lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false })
  l.setData(candles.map((c: any) => ({ time: c.ts, value: price })))
}
