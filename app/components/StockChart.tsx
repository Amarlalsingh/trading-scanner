'use client'

import { useEffect, useRef, useState } from 'react'
import { createChart, IChartApi, ISeriesApi, LineStyle } from 'lightweight-charts'
import { supabase } from '../lib/supabase'

export default function StockChart({ symbol }: { symbol: string }) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const container = containerRef.current
    if (!container) return

    if (chartRef.current) { chartRef.current.remove(); chartRef.current = null }

    // Wait a tick for layout to settle
    const raf = requestAnimationFrame(() => {
      const w = container.clientWidth
      const h = Math.max(container.clientHeight, 400)

      const chart = createChart(container, {
        width: w,
        height: h,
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
        priceFormat: { type: 'volume' },
        priceScaleId: 'volume',
      })
      chart.priceScale('volume').applyOptions({
        scaleMargins: { top: 0.85, bottom: 0 },
      })

      loadData(chart, candleSeries, volumeSeries)

      const ro = new ResizeObserver(() => {
        const nw = container.clientWidth
        const nh = Math.max(container.clientHeight, 400)
        chart.applyOptions({ width: nw, height: nh })
      })
      ro.observe(container)

      return () => { ro.disconnect() }
    })

    return () => {
      cancelAnimationFrame(raf)
      if (chartRef.current) { chartRef.current.remove(); chartRef.current = null }
    }
  }, [symbol])

  const loadData = async (
    chart: IChartApi,
    candleSeries: ISeriesApi<'Candlestick'>,
    volumeSeries: ISeriesApi<'Histogram'>
  ) => {
    try {
      const { data: candles } = await supabase.from('daily_candles')
        .select('ts, open, high, low, close, volume')
        .eq('symbol', symbol).order('ts', { ascending: false }).limit(365)

      if (!candles?.length) { setLoading(false); return }

      // Reverse to chronological order for charting
      candles.reverse()

      candleSeries.setData(candles.map(c => ({
        time: c.ts, open: c.open, high: c.high, low: c.low, close: c.close,
      })))

      volumeSeries.setData(candles.map(c => ({
        time: c.ts, value: c.volume,
        color: c.close >= c.open ? '#22c55e18' : '#ef444418',
      })))

      // 20-SMA
      if (candles.length >= 20) {
        const sma = chart.addLineSeries({
          color: '#f59e0b66', lineWidth: 1,
          priceLineVisible: false, lastValueVisible: false,
        })
        const data = []
        for (let i = 19; i < candles.length; i++) {
          const avg = candles.slice(i - 19, i + 1).reduce((s, c) => s + c.close, 0) / 20
          data.push({ time: candles[i].ts, value: Math.round(avg * 100) / 100 })
        }
        sma.setData(data)
      }

      // Signal markers
      const { data: insights } = await supabase.from('insights')
        .select('detected_on, signal_type, price, score, insight_types(code)')
        .eq('symbol', symbol).order('detected_on', { ascending: true })

      if (insights?.length) {
        candleSeries.setMarkers(insights.map((ins: any) => ({
          time: ins.detected_on,
          position: ins.signal_type === 'BUY' ? 'belowBar' as const : 'aboveBar' as const,
          color: ins.signal_type === 'BUY' ? '#22c55e' : '#ef4444',
          shape: ins.signal_type === 'BUY' ? 'arrowUp' as const : 'arrowDown' as const,
          text: ins.insight_types?.code?.replace('_', ' ') || '',
        })))
      }

      // Pattern lines from detected_signals
      const { data: sigs } = await supabase.from('detected_signals')
        .select('extra, signal_type, buy_price, stop_loss, target_price')
        .eq('symbol', symbol).order('detected_on', { ascending: false }).limit(3)

      if (sigs?.length) {
        const last30 = candles.slice(-60)
        for (const sig of sigs) {
          // Entry line (blue dashed)
          if (sig.buy_price) {
            addHLine(chart, last30, sig.buy_price, '#3b82f6')
          }
          // Target line (green dashed)
          if (sig.target_price) {
            addHLine(chart, last30, sig.target_price, '#22c55e')
          }
          // Stop loss line (red dashed)
          if (sig.stop_loss) {
            addHLine(chart, last30, sig.stop_loss, '#ef4444')
          }
          // Pattern shape lines
          const pts = sig.extra?.drawing_points
          if (pts && Array.isArray(pts) && pts.length >= 2) {
            const line = chart.addLineSeries({
              color: sig.signal_type === 'BUY' ? '#f59e0b' : '#a855f7',
              lineWidth: 2, priceLineVisible: false, lastValueVisible: false,
            })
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
    <div className="relative w-full h-full">
      {loading && (
        <div className="absolute inset-0 flex items-center justify-center bg-[#0b1120]/80 z-10">
          <span className="text-gray-500 text-sm">Loading chart...</span>
        </div>
      )}
      <div ref={containerRef} className="w-full h-full" />
    </div>
  )
}

function addHLine(chart: IChartApi, candles: any[], price: number, color: string) {
  const line = chart.addLineSeries({
    color, lineWidth: 1, lineStyle: LineStyle.Dashed,
    priceLineVisible: false, lastValueVisible: false,
  })
  line.setData(candles.map(c => ({ time: c.ts, value: price })))
}
