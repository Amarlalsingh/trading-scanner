'use client'

import { useEffect, useRef, useState } from 'react'
import { createChart, IChartApi, ISeriesApi, LineStyle } from 'lightweight-charts'
import { supabase } from '../lib/supabase'

interface Props { symbol: string }

export default function StockChart({ symbol }: Props) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!containerRef.current) return

    // Clean up previous chart
    if (chartRef.current) { chartRef.current.remove(); chartRef.current = null }

    const container = containerRef.current
    const chart = createChart(container, {
      width: container.clientWidth,
      height: container.clientHeight || 500,
      layout: { background: { color: '#0b1120' }, textColor: '#6b7280' },
      grid: { vertLines: { color: '#1e293b33' }, horzLines: { color: '#1e293b55' } },
      crosshair: { mode: 0 },
      rightPriceScale: { borderColor: '#1e293b' },
      timeScale: { borderColor: '#1e293b', timeVisible: false },
    })
    chartRef.current = chart

    const candleSeries = chart.addCandlestickSeries({
      upColor: '#22c55e', downColor: '#ef4444',
      borderUpColor: '#22c55e', borderDownColor: '#ef4444',
      wickUpColor: '#22c55e88', wickDownColor: '#ef444488',
    })

    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: 'volume' },
      priceScaleId: 'volume',
    })
    chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } })

    loadData(chart, candleSeries, volumeSeries)

    const onResize = () => {
      if (container) chart.applyOptions({ width: container.clientWidth, height: container.clientHeight })
    }
    const ro = new ResizeObserver(onResize)
    ro.observe(container)

    return () => { ro.disconnect(); chart.remove(); chartRef.current = null }
  }, [symbol])

  const loadData = async (
    chart: IChartApi,
    candleSeries: ISeriesApi<'Candlestick'>,
    volumeSeries: ISeriesApi<'Histogram'>
  ) => {
    try {
      // OHLCV
      const { data: candles } = await supabase.from('daily_candles')
        .select('ts, open, high, low, close, volume')
        .eq('symbol', symbol).order('ts', { ascending: true }).limit(365)

      if (!candles?.length) { setLoading(false); return }

      candleSeries.setData(candles.map(c => ({
        time: c.ts, open: c.open, high: c.high, low: c.low, close: c.close,
      })))
      volumeSeries.setData(candles.map(c => ({
        time: c.ts, value: c.volume,
        color: c.close >= c.open ? '#22c55e22' : '#ef444422',
      })))

      // 20-SMA
      if (candles.length >= 20) {
        const sma = chart.addLineSeries({
          color: '#f59e0b55', lineWidth: 1, priceLineVisible: false, lastValueVisible: false,
        })
        const data = []
        for (let i = 19; i < candles.length; i++) {
          const avg = candles.slice(i - 19, i + 1).reduce((s, c) => s + c.close, 0) / 20
          data.push({ time: candles[i].ts, value: Math.round(avg * 100) / 100 })
        }
        sma.setData(data)
      }

      // Insight markers (buy/sell arrows)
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
        for (const sig of sigs) {
          // Draw entry/SL/target horizontal lines
          if (sig.buy_price) {
            const entryLine = chart.addLineSeries({
              color: '#3b82f6', lineWidth: 1, lineStyle: LineStyle.Dashed,
              priceLineVisible: false, lastValueVisible: false,
            })
            const last2 = candles.slice(-30)
            entryLine.setData(last2.map(c => ({ time: c.ts, value: sig.buy_price })))
          }
          if (sig.target_price) {
            const targetLine = chart.addLineSeries({
              color: '#22c55e', lineWidth: 1, lineStyle: LineStyle.Dashed,
              priceLineVisible: false, lastValueVisible: false,
            })
            const last2 = candles.slice(-30)
            targetLine.setData(last2.map(c => ({ time: c.ts, value: sig.target_price })))
          }
          if (sig.stop_loss) {
            const slLine = chart.addLineSeries({
              color: '#ef4444', lineWidth: 1, lineStyle: LineStyle.Dashed,
              priceLineVisible: false, lastValueVisible: false,
            })
            const last2 = candles.slice(-30)
            slLine.setData(last2.map(c => ({ time: c.ts, value: sig.stop_loss })))
          }

          // Draw pattern-specific lines from extra.drawing_points
          const drawing = sig.extra?.drawing_points
          if (drawing && Array.isArray(drawing) && drawing.length >= 2) {
            const patternLine = chart.addLineSeries({
              color: sig.signal_type === 'BUY' ? '#f59e0b' : '#a855f7',
              lineWidth: 2, lineStyle: LineStyle.Solid,
              priceLineVisible: false, lastValueVisible: false,
            })
            patternLine.setData(drawing.map((p: any) => ({ time: p.date, value: p.price })))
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
