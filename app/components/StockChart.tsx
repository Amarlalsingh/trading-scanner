'use client'

import { useEffect, useRef, useState } from 'react'
import { createChart, IChartApi, ISeriesApi, LineStyle } from 'lightweight-charts'
import { supabase } from '../lib/supabase'

interface Props { symbol: string }

interface Insight {
  detected_on: string
  signal_type: string
  price: number
  score: number
  attributes: any
  insight_types: { code: string; name: string }
}

export default function StockChart({ symbol }: Props) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!containerRef.current) return
    const chart = createChart(containerRef.current, {
      width: containerRef.current.clientWidth,
      height: 500,
      layout: { background: { color: '#111827' }, textColor: '#9ca3af' },
      grid: { vertLines: { color: '#1f293722' }, horzLines: { color: '#1f293744' } },
      crosshair: { mode: 0 },
      rightPriceScale: { borderColor: '#374151' },
      timeScale: { borderColor: '#374151', timeVisible: false },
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
    chart.priceScale('volume').applyOptions({
      scaleMargins: { top: 0.85, bottom: 0 },
    })

    loadData(chart, candleSeries, volumeSeries)

    const onResize = () => {
      if (containerRef.current) chart.applyOptions({ width: containerRef.current.clientWidth })
    }
    window.addEventListener('resize', onResize)
    return () => { window.removeEventListener('resize', onResize); chart.remove() }
  }, [symbol])

  const loadData = async (
    chart: IChartApi,
    candleSeries: ISeriesApi<'Candlestick'>,
    volumeSeries: ISeriesApi<'Histogram'>
  ) => {
    try {
      // Fetch OHLCV
      const { data: candles } = await supabase
        .from('daily_candles')
        .select('ts, open, high, low, close, volume')
        .eq('symbol', symbol)
        .order('ts', { ascending: true })
        .limit(365)

      if (!candles?.length) { setLoading(false); return }

      candleSeries.setData(candles.map(c => ({
        time: c.ts, open: c.open, high: c.high, low: c.low, close: c.close,
      })))

      volumeSeries.setData(candles.map(c => ({
        time: c.ts, value: c.volume,
        color: c.close >= c.open ? '#22c55e33' : '#ef444433',
      })))

      // Fetch insights for markers
      const { data: insights } = await supabase
        .from('insights')
        .select('detected_on, signal_type, price, score, attributes, insight_types(code, name)')
        .eq('symbol', symbol)
        .order('detected_on', { ascending: true })

      if (insights?.length) {
        const markers = insights.map((ins: any) => ({
          time: ins.detected_on,
          position: ins.signal_type === 'BUY' ? 'belowBar' as const : 'aboveBar' as const,
          color: ins.signal_type === 'BUY' ? '#22c55e' : '#ef4444',
          shape: ins.signal_type === 'BUY' ? 'arrowUp' as const : 'arrowDown' as const,
          text: `${ins.insight_types.code} ${ins.score?.toFixed(2) || ''}`,
        }))
        candleSeries.setMarkers(markers)
      }

      // Add 20-SMA line
      if (candles.length >= 20) {
        const sma20Series = chart.addLineSeries({
          color: '#f59e0b88', lineWidth: 1, lineStyle: LineStyle.Solid,
          priceLineVisible: false, lastValueVisible: false,
        })
        const smaData = []
        for (let i = 19; i < candles.length; i++) {
          const slice = candles.slice(i - 19, i + 1)
          const avg = slice.reduce((s, c) => s + c.close, 0) / 20
          smaData.push({ time: candles[i].ts, value: Math.round(avg * 100) / 100 })
        }
        sma20Series.setData(smaData)
      }

      chart.timeScale().fitContent()
    } catch (e) {
      console.error('Chart load error:', e)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="relative">
      {loading && (
        <div className="absolute inset-0 flex items-center justify-center bg-surface/80 z-10">
          <span className="text-gray-500">Loading chart...</span>
        </div>
      )}
      <div ref={containerRef} className="chart-container rounded-lg overflow-hidden" />
    </div>
  )
}
