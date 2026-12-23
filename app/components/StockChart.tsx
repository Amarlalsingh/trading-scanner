'use client'
/**
 * StockChart — interactive candlestick chart with overlays.
 *
 * Sub-modules (pure utilities, no React):
 *   - chart/maUtils.ts    : MA computation (SMA/EMA), config persistence
 *   - chart/candleData.ts : Candle fetching from R2/Supabase, aggregation
 *
 * This file handles:
 *   - Chart lifecycle (create/destroy on symbol/horizon change)
 *   - MA overlay rendering
 *   - Pattern line drawing
 *   - S/R level overlay
 *   - Measure tool (click-to-measure price range)
 *   - H-Line drawing tool
 *   - Toolbar UI (interval, horizon, MA toggles, draw tools)
 */
import { useEffect, useRef, useState, useCallback } from 'react'
import { createChart, IChartApi, ISeriesApi, LineStyle } from 'lightweight-charts'
import { supabase } from '../lib/supabase'

type Horizon = '1W' | '1M' | '3M' | '6M' | '1Y' | '5Y' | 'ALL'
type CandleInterval = '1D' | '1W' | '1M'

const HORIZON_DAYS: Record<Horizon, number> = {
  '1W': 5, '1M': 22, '3M': 66, '6M': 132, '1Y': 260, '5Y': 1300, 'ALL': 50000,
}

const DEFAULT_PERIODS = [10, 20, 50, 100, 200]
// SMA: solid colors, EMA: lighter/shorter = lighter shade
const SMA_COLORS: Record<number, string> = {
  10: '#f59e0b', 20: '#3b82f6', 50: '#a855f7', 100: '#ec4899', 200: '#14b8a6',
}
const EMA_COLORS: Record<number, string> = {
  10: '#fde68a', 20: '#93c5fd', 50: '#c084fc', 200: '#5eead4', 100: '#f9a8d4',
}

interface MAConfig {
  enabled: boolean
  periods: Record<number, { on: boolean; color: string }>
}

function defaultMAConfig(type: 'SMA' | 'EMA'): MAConfig {
  const colors = type === 'SMA' ? SMA_COLORS : EMA_COLORS
  const periods: Record<number, { on: boolean; color: string }> = {}
  if (type === 'EMA') {
    DEFAULT_PERIODS.forEach(p => { periods[p] = { on: [10, 20, 50, 200].includes(p), color: colors[p] } })
    return { enabled: true, periods }
  }
  DEFAULT_PERIODS.forEach(p => { periods[p] = { on: p === 20, color: colors[p] } })
  return { enabled: false, periods }
}

function loadMAConfig(type: 'SMA' | 'EMA'): MAConfig {
  try {
    const raw = localStorage.getItem(`ma_${type}`)
    if (raw) return JSON.parse(raw)
  } catch {}
  return defaultMAConfig(type)
}

function saveMAConfig(type: 'SMA' | 'EMA', cfg: MAConfig) {
  localStorage.setItem(`ma_${type}`, JSON.stringify(cfg))
}

function computeSMA(closes: number[], period: number): (number | null)[] {
  const out: (number | null)[] = []
  let sum = 0
  for (let i = 0; i < closes.length; i++) {
    sum += closes[i]
    if (i >= period) sum -= closes[i - period]
    out.push(i >= period - 1 ? Math.round((sum / period) * 100) / 100 : null)
  }
  return out
}

function computeEMA(closes: number[], period: number): (number | null)[] {
  const out: (number | null)[] = []
  const k = 2 / (period + 1)
  let ema: number | null = null
  for (let i = 0; i < closes.length; i++) {
    if (i < period - 1) { out.push(null); continue }
    if (ema === null) {
      ema = closes.slice(0, period).reduce((a, b) => a + b, 0) / period
    } else {
      ema = closes[i] * k + ema * (1 - k)
    }
    out.push(Math.round(ema * 100) / 100)
  }
  return out
}

function aggregateCandles(candles: any[], interval: CandleInterval) {
  if (interval === '1D') return candles
  const buckets = new Map<string, any>()
  for (const c of candles) {
    let key: string
    if (interval === '1W') {
      const d = new Date(c.ts + 'T00:00:00')
      const mon = new Date(d)
      mon.setDate(d.getDate() - ((d.getDay() + 6) % 7))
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

const R2_PUBLIC_URL = process.env.NEXT_PUBLIC_R2_URL || 'https://trading-scanner.amarlalsingh1503.workers.dev'

let _cacheVersion: string | null = null
async function getCacheVersion(): Promise<string> {
  if (_cacheVersion) return _cacheVersion
  try {
    const res = await fetch(`${R2_PUBLIC_URL}/cache_version.txt`, { cache: 'no-store' })
    if (res.ok) _cacheVersion = (await res.text()).trim()
  } catch {}
  return _cacheVersion || new Date().toISOString().slice(0, 13)
}

async function fetchAllCandles(symbol: string, maxRows: number) {
  const isIndex = symbol.includes(' ') || symbol.startsWith('Nifty') || symbol.startsWith('NIFTY') || symbol === 'India VIX'
  const r2Key = isIndex
    ? `indices/${symbol.toLowerCase().replace(/ /g, '-')}.csv`
    : `candles/${symbol.toLowerCase()}.csv`

  try {
    const v = await getCacheVersion()
    const res = await fetch(`${R2_PUBLIC_URL}/${r2Key}?v=${v}`)
    if (!res.ok) throw new Error(`R2 ${res.status}`)
    const text = await res.text()
    const lines = text.trim().split('\n')
    const candles = lines.slice(1).slice(-maxRows)
      .map(line => {
        const [date, open, high, low, close, volume] = line.split(',')
        return { ts: date, open: +open, high: +high, low: +low, close: +close, volume: +(volume || 0) }
      })
      .filter(c => c.ts && !isNaN(c.close))
    if (candles.length) return candles
  } catch {}

  // Fallback: fetch from Supabase indices table for index symbols
  if (isIndex) {
    try {
      const { data } = await supabase.from('indices')
        .select('date, open, high, low, close')
        .eq('name', symbol)
        .order('date', { ascending: true })
        .limit(maxRows)
      if (data?.length) return data.map((r: any) => ({
        ts: r.date, open: +r.open, high: +r.high, low: +r.low, close: +r.close, volume: 0,
      }))
    } catch {}
  }

  return []
}

// ── MA Settings Popover ────────────────────────────────

function MAToggle({ type, config, onChange }: {
  type: 'SMA' | 'EMA'
  config: MAConfig
  onChange: (c: MAConfig) => void
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const handler = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const toggle = () => {
    const next = { ...config, enabled: !config.enabled }
    saveMAConfig(type, next)
    onChange(next)
  }

  const togglePeriod = (p: number) => {
    const next = { ...config, periods: { ...config.periods, [p]: { ...config.periods[p], on: !config.periods[p].on } } }
    saveMAConfig(type, next)
    onChange(next)
  }

  const setColor = (p: number, color: string) => {
    const next = { ...config, periods: { ...config.periods, [p]: { ...config.periods[p], color } } }
    saveMAConfig(type, next)
    onChange(next)
  }

  return (
    <div ref={ref} className="relative flex items-center">
      {/* Eye toggle */}
      <button onClick={toggle} title={`Toggle ${type}`}
        className={`flex items-center gap-1 px-1.5 py-0.5 rounded text-[11px] font-medium transition ${config.enabled ? 'text-white bg-[var(--surface-light)]' : 'text-[var(--text-muted)] hover:text-[var(--text)]'}`}>
        <svg className="w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
          {config.enabled
            ? <><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" /><circle cx="12" cy="12" r="3" /></>
            : <><path d="M17.94 17.94A10.07 10.07 0 0112 20c-7 0-11-8-11-8a18.45 18.45 0 015.06-5.94" /><path d="M9.9 4.24A9.12 9.12 0 0112 4c7 0 11 8 11 8a18.5 18.5 0 01-2.16 3.19" /><line x1="1" y1="1" x2="23" y2="23" /></>}
        </svg>
        {type}
      </button>

      {/* Gear icon */}
      <button onClick={() => setOpen(o => !o)} className="text-[var(--text-muted)] hover:text-[var(--text)] p-0.5 transition">
        <svg className="w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
          <path d="M12.22 2h-.44a2 2 0 00-2 2v.18a2 2 0 01-1 1.73l-.43.25a2 2 0 01-2 0l-.15-.08a2 2 0 00-2.73.73l-.22.38a2 2 0 00.73 2.73l.15.1a2 2 0 011 1.72v.51a2 2 0 01-1 1.74l-.15.09a2 2 0 00-.73 2.73l.22.38a2 2 0 002.73.73l.15-.08a2 2 0 012 0l.43.25a2 2 0 011 1.73V20a2 2 0 002 2h.44a2 2 0 002-2v-.18a2 2 0 011-1.73l.43-.25a2 2 0 012 0l.15.08a2 2 0 002.73-.73l.22-.39a2 2 0 00-.73-2.73l-.15-.08a2 2 0 01-1-1.74v-.5a2 2 0 011-1.74l.15-.09a2 2 0 00.73-2.73l-.22-.38a2 2 0 00-2.73-.73l-.15.08a2 2 0 01-2 0l-.43-.25a2 2 0 01-1-1.73V4a2 2 0 00-2-2z" />
          <circle cx="12" cy="12" r="3" />
        </svg>
      </button>

      {/* Dropdown */}
      {open && (
        <div className="absolute top-full left-0 mt-1 bg-[var(--surface)] border border-[var(--border)] rounded-lg p-2 z-[100] shadow-xl min-w-[160px]">
          <div className="text-[10px] text-[var(--text-muted)] uppercase mb-1.5">{type} Periods</div>
          {DEFAULT_PERIODS.map(p => (
            <div key={p} className="flex items-center gap-2 py-1">
              <button onClick={() => togglePeriod(p)}
                className={`w-4 h-4 rounded border flex items-center justify-center text-[9px] ${config.periods[p]?.on ? 'bg-blue-600 border-blue-500 text-white' : 'border-[var(--border)]'}`}>
                {config.periods[p]?.on && '✓'}
              </button>
              <span className="text-xs text-[var(--text)] flex-1">{p}</span>
              <input type="color" value={config.periods[p]?.color || (type === 'EMA' ? EMA_COLORS : SMA_COLORS)[p]}
                onChange={e => setColor(p, e.target.value)}
                className="w-5 h-4 rounded cursor-pointer border-0 bg-transparent" />
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ── Main Chart ─────────────────────────────────────────

export default function StockChart({ symbol, overlayLines, activeSignalPattern, showPatternOverlaysDefault = true }: { symbol: string; overlayLines?: { price: number; color: string; label: string }[]; activeSignalPattern?: string; showPatternOverlaysDefault?: boolean }) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<IChartApi | null>(null)
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null)
  const candlesRef = useRef<any[]>([])
  const maSeriesRef = useRef<ISeriesApi<'Line'>[]>([])
  const [loading, setLoading] = useState(true)
  const [horizon, setHorizon] = useState<Horizon | null>('1Y')
  const [activeHorizon, setActiveHorizon] = useState<Horizon>('1Y')
  const userPickedHorizon = useRef(false)
  const userBaseHorizon = useRef<Horizon>('1Y')
  const [interval, setInterval] = useState<CandleInterval>('1D')
  const [smaConfig, setSmaConfig] = useState<MAConfig>(() => loadMAConfig('SMA'))
  const [emaConfig, setEmaConfig] = useState<MAConfig>(() => loadMAConfig('EMA'))
  const [showPatterns, setShowPatterns] = useState(showPatternOverlaysDefault)
  const [showSR, setShowSR] = useState(false)
  const patternSeriesRef = useRef<{series: ISeriesApi<'Line'>; pattern: string}[]>([])
  const overlaySeriesRef = useRef<ISeriesApi<'Line'>[]>([])
  const srSeriesRef = useRef<ISeriesApi<'Line'>[]>([])
  const surferEmaSeriesRef = useRef<ISeriesApi<'Line'>[]>([])
  const userLineSeriesRef = useRef<ISeriesApi<'Line'>[]>([])
  const [drawMode, setDrawMode] = useState<'none' | 'hline' | 'measure'>('none')
  const [measurePoints, setMeasurePoints] = useState<{ price: number; time: string }[]>([])
  const [measureResult, setMeasureResult] = useState<string | null>(null)
  const [measureHover, setMeasureHover] = useState<{ pct: string; bars: number; y1: number; y2: number; x1: number; x2: number } | null>(null)
  // Completed rectangle — persists after measurement, null when cleared
  const [measureRect, setMeasureRect] = useState<{ pct: string; bars: number; y1: number; y2: number; x1: number; x2: number; label: string } | null>(null)
  const [measureRectSelected, setMeasureRectSelected] = useState(false)
  const measureSeriesRef = useRef<ISeriesApi<'Line'>[]>([])

  useEffect(() => {
    setShowPatterns(showPatternOverlaysDefault)
  }, [showPatternOverlaysDefault, symbol])

  // Load/save user horizontal lines from localStorage
  const getUserLines = (sym: string): number[] => {
    try { return JSON.parse(localStorage.getItem(`hlines_${sym}`) || '[]') } catch { return [] }
  }
  const saveUserLines = (sym: string, lines: number[]) => {
    localStorage.setItem(`hlines_${sym}`, JSON.stringify(lines))
  }

  const drawUserLines = useCallback(() => {
    const chart = chartRef.current
    const candles = candlesRef.current
    if (!chart || !candles.length) return
    userLineSeriesRef.current.forEach(s => { try { chart.removeSeries(s) } catch {} })
    userLineSeriesRef.current = []
    const lines = getUserLines(symbol)
    for (const price of lines) {
      const s = addHL(chart, candles, price, '#f59e0b')
      if (s) {
        s.applyOptions({ lastValueVisible: true, title: `${price}` })
        userLineSeriesRef.current.push(s)
      }
    }
  }, [symbol])

  // Redraw user lines after data loads
  useEffect(() => { if (!loading) drawUserLines() }, [loading, symbol, drawUserLines])

  // Toggle pattern + surfer EMA visibility when active signal changes
  useEffect(() => {
    for (const { series, pattern } of patternSeriesRef.current) {
      try {
        const visible = showPatterns && (!activeSignalPattern || pattern === activeSignalPattern)
        series.applyOptions({ visible })
      } catch {}
    }
    // Surfer EMAs remain visible independently from pattern overlays.
    for (const s of surferEmaSeriesRef.current) {
      try {
        const visible = !activeSignalPattern || activeSignalPattern.startsWith('Surfer')
        s.applyOptions({ visible })
      } catch {}
    }
  }, [activeSignalPattern, showPatterns])

  // Escape/Delete key: cancel draw mode OR delete selected rectangle
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape' || e.key === 'Delete') {
        if (measureRectSelected || measureRect) {
          setMeasureRect(null)
          setMeasureRectSelected(false)
          setMeasureResult(null)
          const chart = chartRef.current
          if (chart) measureSeriesRef.current.forEach(s => { try { chart.removeSeries(s) } catch {} })
          measureSeriesRef.current = []
        }
        if (drawMode !== 'none') {
          setDrawMode('none')
          setMeasurePoints([])
          setMeasureHover(null)
        }
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [drawMode, measureRect, measureRectSelected])

  // Live mouse tracking for measure rectangle
  useEffect(() => {
    const chart = chartRef.current
    const container = containerRef.current
    if (!chart || !container || drawMode !== 'measure' || measurePoints.length === 0) {
      setMeasureHover(null)
      return
    }
    const cs = candleSeriesRef.current
    if (!cs) return

    const handler = (param: any) => {
      if (!param.point) return
      const hoverPrice = cs.coordinateToPrice(param.point.y)
      if (hoverPrice === null || !isFinite(hoverPrice)) return

      const anchorPrice = measurePoints[0].price
      const anchorY = cs.priceToCoordinate(anchorPrice)
      if (anchorY === null) return

      const diff = hoverPrice - anchorPrice
      const pct = (diff / anchorPrice * 100).toFixed(1)

      // Count bars
      const candles = candlesRef.current
      const anchorTime = measurePoints[0].time
      const idx1 = candles.findIndex((c: any) => c.ts >= anchorTime)
      const idx2 = candles.findIndex((c: any) => c.ts >= (param.time as string))
      const bars = Math.abs((idx2 >= 0 ? idx2 : candles.length - 1) - (idx1 >= 0 ? idx1 : 0))

      // Get x coordinates from time scale
      const x1 = chart.timeScale().timeToCoordinate(anchorTime as any) ?? param.point.x
      const x2 = param.point.x

      setMeasureHover({
        pct: `${diff >= 0 ? '+' : ''}${pct}%`,
        bars,
        y1: anchorY,
        y2: param.point.y,
        x1,
        x2,
      })
    }

    chart.subscribeCrosshairMove(handler)
    return () => chart.unsubscribeCrosshairMove(handler)
  }, [drawMode, measurePoints])

  // Chart click handler for drawing tools
  useEffect(() => {
    const chart = chartRef.current
    if (!chart || drawMode === 'none') return

    const handler = (param: any) => {
      if (!param.point) return
      const cs = candleSeriesRef.current
      if (!cs) return

      // Convert Y pixel to price
      const clickPrice = cs.coordinateToPrice(param.point.y)
      if (clickPrice === null || !isFinite(clickPrice)) return
      const roundedPrice = Math.round(clickPrice * 100) / 100

      if (drawMode === 'hline') {
        const lines = getUserLines(symbol)
        lines.push(roundedPrice)
        saveUserLines(symbol, lines)
        drawUserLines()
        setDrawMode('none')
      } else if (drawMode === 'measure') {
        setMeasurePoints(prev => {
          const chart = chartRef.current
          const candles = candlesRef.current
          const newPoint = { price: roundedPrice, time: param.time as string }

          if (prev.length === 0) {
            // First click — draw a dashed line at this price
            if (chart) {
              measureSeriesRef.current.forEach(s => { try { chart.removeSeries(s) } catch {} })
              measureSeriesRef.current = []
              const s = chart.addLineSeries({ color: '#60a5fa', lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false, lastValueVisible: true, title: `₹${roundedPrice}` })
              s.setData(candles.map((c: any) => ({ time: c.ts, value: roundedPrice })))
              measureSeriesRef.current.push(s)
            }
            return [newPoint]
          }

          // Second click — compute result and draw second line
          const a = prev[0].price, b = roundedPrice
          const t1 = prev[0].time, t2 = param.time as string
          const diff = b - a
          const pct = ((b - a) / a * 100).toFixed(1)

          // Count bars between the two times
          const idx1 = candles.findIndex((c: any) => c.ts >= t1)
          const idx2 = candles.findIndex((c: any) => c.ts >= t2)
          const bars = Math.abs(idx2 - idx1)

          if (chart) {
            // Draw second line
            const s2 = chart.addLineSeries({ color: '#60a5fa', lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false, lastValueVisible: true, title: `₹${roundedPrice}` })
            s2.setData(candles.map((c: any) => ({ time: c.ts, value: roundedPrice })))
            measureSeriesRef.current.push(s2)
          }

          const label = `${diff >= 0 ? '+' : ''}${diff.toFixed(2)} (${diff >= 0 ? '+' : ''}${pct}%) · ${bars} bars`
          setMeasureResult(label)
          setDrawMode('none')
          setMeasureHover(null)

          // Save persistent rectangle — compute pixel coords
          const chart2 = chartRef.current
          const cs2 = candleSeriesRef.current
          if (chart2 && cs2) {
            const y1 = cs2.priceToCoordinate(a) ?? 0
            const y2 = cs2.priceToCoordinate(b) ?? 0
            const x1 = chart2.timeScale().timeToCoordinate(prev[0].time as any) ?? 0
            const x2 = chart2.timeScale().timeToCoordinate(param.time as any) ?? 0
            setMeasureRect({ pct: `${diff >= 0 ? '+' : ''}${pct}%`, bars, y1, y2, x1, x2, label })
          }
          return []
        })
      }
    }

    chart.subscribeClick(handler)
    return () => chart.unsubscribeClick(handler)
  }, [drawMode, symbol, drawUserLines])

  // Fetch and draw S/R levels
  useEffect(() => {
    const chart = chartRef.current
    const candles = candlesRef.current
    // Remove old SR lines
    srSeriesRef.current.forEach(s => { try { chart?.removeSeries(s) } catch {} })
    srSeriesRef.current = []
    if (!chart || !candles.length || !showSR) return

    const fetchSR = async () => {
      // Try R2 CDN first, fall back to Supabase
      let levels: { price: number; type: string; strength: number; origin?: string }[] = []
      try {
        const v = await getCacheVersion()
        const res = await fetch(`${R2_PUBLIC_URL}/sr/${symbol.toLowerCase()}.json?v=${v}`)
        if (res.ok) levels = await res.json()
      } catch {}
      if (!levels.length) {
        const { data } = await supabase.from('market_cache').select('data').eq('sector', `_sr_${symbol}`).limit(1)
        levels = data?.[0]?.data || []
      }
      if (!levels.length) return
      for (const level of levels) {
        try {
          // Draw from origin date (if available) to end of chart
          const originDate = level.origin || candles[Math.max(0, candles.length - 120)].ts
          const lineData = candles
            .filter((c: any) => c.ts >= originDate)
            .map((c: any) => ({ time: c.ts, value: level.price }))
          if (!lineData.length) continue
          const isSupport = level.type === 'support'
          const s = chart.addLineSeries({
            color: isSupport ? '#22c55e88' : '#ef444488',
            lineWidth: level.strength >= 3 ? 2 : 1,
            lineStyle: level.strength >= 3 ? LineStyle.Dashed : LineStyle.Dotted,
            priceLineVisible: false, lastValueVisible: true,
            title: `${isSupport ? 'S' : 'R'} ₹${Math.round(level.price)}`,
            crosshairMarkerVisible: false,
            autoscaleInfoProvider: () => null,
          })
          s.setData(lineData)
          srSeriesRef.current.push(s)
        } catch {}
      }
    }
    fetchSR()
  }, [showSR, symbol, loading])

  // Draw/remove overlay lines (target, SL) when prop changes
  useEffect(() => {
    const chart = chartRef.current
    const candles = candlesRef.current
    if (!chart || !candles.length) return

    // Remove old overlays
    overlaySeriesRef.current.forEach(s => { try { chart.removeSeries(s) } catch {} })
    overlaySeriesRef.current = []

    if (!overlayLines?.length) return

    const tail = candles.slice(-60)
    if (!tail.length) return

    for (const line of overlayLines) {
      try {
        const data = tail.map((c: any) => ({ time: c.ts, value: line.price }))
        const s = chart.addLineSeries({
          color: line.color, lineWidth: 1, lineStyle: LineStyle.Dashed,
          priceLineVisible: false, lastValueVisible: true, title: line.label,
          crosshairMarkerVisible: false,
        })
        s.setData(data)
        overlaySeriesRef.current.push(s)
      } catch {}
    }
  }, [overlayLines, loading])   // loading: lines passed before the candles arrive are drawn once they do

  // Deselect horizon button when user manually scrolls/zooms the time axis
  const ignoreRangeChange = useRef(false)
  useEffect(() => {
    const chart = chartRef.current
    if (!chart) return
    const handler = () => {
      if (ignoreRangeChange.current) return
      setHorizon(null)
    }
    chart.timeScale().subscribeVisibleLogicalRangeChange(handler)
    return () => chart.timeScale().unsubscribeVisibleLogicalRangeChange(handler)
  })

  // Detect dark mode
  const [isDark, setIsDark] = useState(false)
  useEffect(() => {
    const check = () => setIsDark(document.documentElement.classList.contains('dark'))
    check()
    const obs = new MutationObserver(check)
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
    return () => obs.disconnect()
  }, [])

  // Draw/redraw MA lines without recreating the whole chart
  const drawMAs = useCallback(() => {
    const chart = chartRef.current
    const candles = candlesRef.current
    if (!chart || !candles.length) return

    // Remove old MA series
    maSeriesRef.current.forEach(s => { try { chart.removeSeries(s) } catch {} })
    maSeriesRef.current = []

    const closes = candles.map((c: any) => c.close)
    const times = candles.map((c: any) => c.ts)

    const drawOne = (values: (number | null)[], color: string) => {
      const series = chart.addLineSeries({ color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false })
      const data = values.map((v, i) => v !== null ? { time: times[i], value: v } : null).filter(Boolean) as any[]
      series.setData(data)
      maSeriesRef.current.push(series)
    }

    if (smaConfig.enabled) {
      for (const p of DEFAULT_PERIODS) {
        const pc = smaConfig.periods[p]
        if (pc?.on && candles.length >= p) drawOne(computeSMA(closes, p), pc.color)
      }
    }
    if (emaConfig.enabled) {
      for (const p of DEFAULT_PERIODS) {
        const pc = emaConfig.periods[p]
        if (pc?.on && candles.length >= p) drawOne(computeEMA(closes, p), pc.color)
      }
    }
  }, [smaConfig, emaConfig])

  // Redraw MAs when config changes (without refetching data)
  useEffect(() => { drawMAs() }, [drawMAs])

  useEffect(() => {
    const container = containerRef.current
    if (!container) return
    if (chartRef.current) { chartRef.current.remove(); chartRef.current = null }
    candlesRef.current = []
    setLoading(true)
    setActiveHorizon(userBaseHorizon.current)
    setHorizon(userBaseHorizon.current)
    userPickedHorizon.current = false

    let disposed = false
    let ro: ResizeObserver | null = null

    const raf = requestAnimationFrame(() => {
      if (disposed) return
      const bg = isDark ? '#0b1120' : '#ffffff'
      const text = isDark ? '#6b7280' : '#9ca3af'
      const grid = isDark ? '#1e293b' : '#e5e7eb'
      const border = isDark ? '#1e293b' : '#e5e7eb'

      const chart = createChart(container, {
        width: container.clientWidth,
        height: Math.max(container.clientHeight, 400),
        layout: { background: { color: bg }, textColor: text, fontSize: 11 },
        grid: { vertLines: { color: grid + '22' }, horzLines: { color: grid + '44' } },
        crosshair: { mode: 0 },
        rightPriceScale: { borderColor: border, scaleMargins: { top: 0.05, bottom: 0.2 } },
        timeScale: { borderColor: border, timeVisible: false, minBarSpacing: 2, rightOffset: 5 },
      })
      chartRef.current = chart

      const cs = chart.addCandlestickSeries({
        upColor: '#089981', downColor: '#F23645',
        borderUpColor: '#089981', borderDownColor: '#F23645',
        wickUpColor: '#08998199', wickDownColor: '#F2364599',
      })
      candleSeriesRef.current = cs
      const vs = chart.addHistogramSeries({ priceFormat: { type: 'volume' }, priceScaleId: 'volume' })
      chart.priceScale('volume').applyOptions({ scaleMargins: { top: 0.85, bottom: 0 } })

      loadData(chart, cs, vs)

      ro = new ResizeObserver(() => {
        if (chartRef.current === chart) {
          chart.applyOptions({ width: container.clientWidth, height: Math.max(container.clientHeight, 400) })
        }
      })
      ro.observe(container)
    })

    return () => {
      disposed = true
      cancelAnimationFrame(raf)
      ro?.disconnect()
      if (chartRef.current) { chartRef.current.remove(); chartRef.current = null }
    }
  }, [symbol, activeHorizon, interval, isDark])

  const loadData = async (chart: IChartApi, cs: ISeriesApi<'Candlestick'>, vs: ISeriesApi<'Histogram'>) => {
    setLoading(true)
    try {
      const raw = await fetchAllCandles(symbol, HORIZON_DAYS[activeHorizon])
      if (!raw.length) { setLoading(false); return }
      if (chartRef.current !== chart) return // chart was disposed during fetch

      const candles = aggregateCandles(raw, interval)
      candlesRef.current = candles

      cs.setData(candles.map((c: any) => ({ time: c.ts, open: c.open, high: c.high, low: c.low, close: c.close })))
      vs.setData(candles.map((c: any) => ({ time: c.ts, value: c.volume, color: c.close >= c.open ? '#08998142' : '#F2364542' })))

      // Pattern lines — try CDN first, fall back to Supabase
      let sigs: any[] = []
      try {
        const v = await getCacheVersion()
        const res = await fetch(`${R2_PUBLIC_URL}/api/signals.json?v=${v}`)
        if (res.ok) {
          const all = await res.json()
          sigs = (all as any[]).filter(s => s.symbol === symbol).sort((a: any, b: any) => (b.confidence ?? 0) - (a.confidence ?? 0)).slice(0, 5)
        }
      } catch {}
      if (!sigs.length) {
        const { data } = await supabase.from('signals')
          .select('pattern, drawing, signal_type, buy_price, stop_loss, target_price, confidence')
          .eq('symbol', symbol).order('confidence', { ascending: false }).limit(5)
        sigs = data || []
      }
      if (chartRef.current !== chart) return
      if (sigs?.length) {
        const tail = candles.slice(-60)
        const allDates = candles.map((c: any) => c.ts)
        const allDatesSet = new Set(allDates)
        patternSeriesRef.current = []

        // Snap a date to nearest available candle date
        const firstDate = allDates[0], lastDate = allDates[allDates.length - 1]
        const snapDate = (d: string) => {
          const ds = d.slice(0, 10)
          if (allDatesSet.has(ds)) return ds
          return allDates.find(cd => cd >= ds) || lastDate
        }

        const daysBetween = (a: string, b: string) => (new Date(b).getTime() - new Date(a).getTime()) / 86400000

        const cleanPts = (raw: any[]) => {
          if (!raw?.length) return []
          const sorted = raw
            .filter((p: any) => p.date != null && p.price != null)
            .map((p: any) => ({ date: p.date.slice(0, 10), price: p.price }))
            .sort((a: any, b: any) => a.date.localeCompare(b.date))
          if (!sorted.length) return []

          // Clip to visible range, interpolating at the edge to preserve slope
          const clipped: {date: string; price: number}[] = []
          for (const p of sorted) {
            if (p.date < firstDate) continue
            if (p.date > lastDate) break
            clipped.push({ ...p, date: snapDate(p.date) })
          }
          // Interpolate at firstDate if earliest point is before loaded range
          if (sorted[0].date < firstDate && sorted.length >= 2) {
            // Find the segment that crosses firstDate
            for (let i = 0; i < sorted.length - 1; i++) {
              if (sorted[i].date < firstDate && sorted[i + 1].date >= firstDate) {
                const total = daysBetween(sorted[i].date, sorted[i + 1].date)
                if (total > 0) {
                  const frac = daysBetween(sorted[i].date, firstDate) / total
                  const price = Math.round((sorted[i].price + frac * (sorted[i + 1].price - sorted[i].price)) * 100) / 100
                  clipped.unshift({ date: firstDate, price })
                }
                break
              }
            }
          }
          return clipped.filter((p, i, arr) => !i || p.date !== arr[i - 1].date)
        }

        const addPatternLine = (data: any[], opts: any, patternName: string) => {
          const l = chart.addLineSeries({ ...opts, priceLineVisible: false, lastValueVisible: false, visible: showPatterns,
            autoscaleInfoProvider: () => null })
          l.setData(data)
          patternSeriesRef.current.push({series: l, pattern: patternName})
        }

        for (const s of sigs) {
          try {
            const patName = (s as any).pattern || ''
            const drawingType = s.drawing?.type
            // Pattern curve (cup shape, triangle edges, etc.)
            const rawPts = Array.isArray(s.drawing) ? s.drawing : s.drawing?.points
            const pts = cleanPts(rawPts || [])
            if (pts?.length >= 2) {
              const isHarmonic = drawingType === 'harmonic'
              const line = chart.addLineSeries({
                color: isHarmonic ? '#e879f9' : (s.signal_type === 'BUY' ? '#f59e0b' : '#a855f7'),
                lineWidth: 2, priceLineVisible: false, lastValueVisible: false, visible: showPatterns,
                autoscaleInfoProvider: () => null,
              })
              line.setData(pts.map((p: any) => ({ time: p.date.slice(0, 10), value: p.price })))
              patternSeriesRef.current.push({series: line, pattern: patName})

              // Add XABCD labels as markers for harmonic patterns
              if (isHarmonic && rawPts?.length >= 4) {
                const markers = rawPts
                  .filter((p: any) => p.label && p.date && p.price)
                  .map((p: any) => ({
                    time: p.date.slice(0, 10),
                    position: p.price > (rawPts[0]?.price + rawPts[1]?.price) / 2 ? 'aboveBar' as const : 'belowBar' as const,
                    color: '#e879f9',
                    shape: 'circle' as const,
                    text: p.label,
                  }))
                if (markers.length) line.setMarkers(markers)
              }
            }

            // Breakout/trendline/resistance line — bold for 52W Breakout
            const blPts = cleanPts(s.drawing?.breakout_line || [])
            if (blPts?.length >= 2) {
              const is52W = (s as any).pattern?.includes('52W')
              addPatternLine(blPts.map((p: any) => ({ time: p.date.slice(0, 10), value: p.price })),
                { color: is52W ? '#06b6d4' : '#06b6d4', lineWidth: is52W ? 3 : 2, lineStyle: LineStyle.Solid, crosshairMarkerVisible: false }, patName)
            }
          } catch {}
        }
      }

      // Auto-show surfing EMA — use already-fetched sigs
      surferEmaSeriesRef.current.forEach(s => { try { chart.removeSeries(s) } catch {} })
      surferEmaSeriesRef.current = []
      const surferSigs = sigs.filter((s: any) => (s.pattern || '').startsWith('Surfer'))
      if (chartRef.current !== chart) return
      if (surferSigs?.length) {
        const drawnPeriods = new Set<number>()
        for (const sig of surferSigs) {
          const emaPeriod = sig.drawing?.ema_period
          if (!emaPeriod || drawnPeriods.has(emaPeriod) || candles.length < emaPeriod) continue
          drawnPeriods.add(emaPeriod)
          const closes = candles.map((c: any) => c.close)
          const k = 2 / (emaPeriod + 1)
          let emaVal: number | null = null
          const emaData: any[] = []
          for (let i = 0; i < closes.length; i++) {
            if (i < emaPeriod - 1) continue
            if (emaVal === null) {
              emaVal = closes.slice(0, emaPeriod).reduce((a: number, b: number) => a + b, 0) / emaPeriod
            } else {
              emaVal = closes[i] * k + emaVal * (1 - k)
            }
            emaData.push({ time: candles[i].ts, value: Math.round(emaVal * 100) / 100 })
          }
          if (emaData.length) {
            const colors: Record<number, string> = { 9: '#ec4899', 21: '#a855f7', 50: '#14b8a6', 63: '#f59e0b' }
            const emaLine = chart.addLineSeries({ color: colors[emaPeriod] || '#14b8a6', lineWidth: 2, priceLineVisible: false, lastValueVisible: true, title: `${emaPeriod} EMA`, visible: showPatterns })
            emaLine.setData(emaData)
            surferEmaSeriesRef.current.push(emaLine)
          }
        }
      }

      // Draw MAs after data is loaded
      drawMAs()

      // Fit content LAST — after all series are drawn
      ignoreRangeChange.current = true
      chart.timeScale().fitContent()
      setTimeout(() => { ignoreRangeChange.current = false }, 100)
    } catch (e) { console.error(e) }
    finally { setLoading(false) }
  }

  return (
    <div className="relative w-full h-full flex flex-col">
      {/* Toolbar */}
      <div className="flex items-center gap-1 px-2 py-1 border-b border-gray-800/50 flex-shrink-0 overflow-x-auto scrollbar-hide relative"
        style={{ zIndex: 10 }}>
        {/* Interval group */}
        <div className="flex items-center gap-0.5 bg-gray-800/40 rounded px-1 py-0.5">
          {(['1D', '1W', '1M'] as CandleInterval[]).map(i => (
            <button key={i} onClick={() => setInterval(i)}
              className={`px-1.5 py-0.5 rounded text-[11px] font-medium transition ${interval === i ? 'text-white bg-blue-600/50' : 'text-gray-500 hover:text-gray-300'}`}>
              {i === '1D' ? 'D' : i === '1W' ? 'W' : 'M'}
            </button>
          ))}
        </div>

        <div className="w-px h-3.5 bg-gray-800 flex-shrink-0" />

        {/* Horizon group */}
        <div className="flex items-center gap-0.5">
          {(['1M', '3M', '6M', '1Y', '5Y'] as Horizon[]).map(h => (
            <button key={h} onClick={() => { userPickedHorizon.current = true; userBaseHorizon.current = h; setHorizon(h); setActiveHorizon(h) }}
              className={`px-1.5 py-0.5 rounded text-[11px] transition ${activeHorizon === h ? 'text-white bg-gray-700' : 'text-gray-500 hover:text-gray-300'}`}>
              {h}
            </button>
          ))}
        </div>

        <div className="w-px h-3.5 bg-gray-800 flex-shrink-0" />

        {/* Overlays group */}
        <div className="flex items-center gap-1">
          <MAToggle type="EMA" config={emaConfig} onChange={setEmaConfig} />
          <MAToggle type="SMA" config={smaConfig} onChange={setSmaConfig} />
          <button onClick={() => {
            setShowPatterns(v => {
              const next = !v
              patternSeriesRef.current.forEach(s => { try { s.series.applyOptions({ visible: next }) } catch {} })
              return next
            })
          }} className={`px-1.5 py-0.5 rounded text-[11px] font-medium transition ${showPatterns ? 'text-white bg-gray-700' : 'text-gray-600 hover:text-gray-400'}`}>
            Patterns
          </button>
          <button onClick={() => setShowSR(v => !v)}
            className={`px-1.5 py-0.5 rounded text-[11px] font-medium transition ${showSR ? 'text-white bg-gray-700' : 'text-gray-600 hover:text-gray-400'}`}>
            Support/Resist
          </button>
        </div>

        <div className="w-px h-3.5 bg-gray-800 flex-shrink-0" />

        {/* Draw tools */}
        <div className="flex items-center gap-0.5">
          <button onClick={() => { setDrawMode(d => d === 'hline' ? 'none' : 'hline'); setMeasureResult(null) }}
            title="Draw horizontal line"
            className={`px-1.5 py-0.5 rounded text-[11px] transition ${drawMode === 'hline' ? 'text-amber-400 bg-amber-500/20' : 'text-gray-600 hover:text-gray-400'}`}>
            H-Line
          </button>
          <button onClick={() => { 
            setDrawMode(d => d === 'measure' ? 'none' : 'measure')
            setMeasurePoints([])
            setMeasureResult(null)
            const chart = chartRef.current
            if (chart) measureSeriesRef.current.forEach(s => { try { chart.removeSeries(s) } catch {} })
            measureSeriesRef.current = []
          }}
            title="Measure price range"
            className={`px-1.5 py-0.5 rounded text-[11px] transition ${drawMode === 'measure' ? 'text-blue-400 bg-blue-500/20' : 'text-gray-600 hover:text-gray-400'}`}>
            Measure
          </button>
          {getUserLines(symbol).length > 0 && (
            <button onClick={() => { saveUserLines(symbol, []); drawUserLines() }}
              className="px-1.5 py-0.5 rounded text-[11px] text-red-400/60 hover:text-red-400 transition">✕</button>
          )}
        </div>

        {drawMode !== 'none' && <span className="text-[10px] text-gray-500 animate-pulse flex-shrink-0">Click chart...</span>}
      </div>
      <div className="flex-1 min-h-0 relative">
        {loading && <div className="absolute inset-0 flex items-center justify-center bg-white/80 dark:bg-[#0b1120]/80 z-10"><span className="text-gray-500 text-sm">Loading...</span></div>}
        {/* Legend overlay */}
        <div className="absolute top-2 left-3 z-[5] pointer-events-none opacity-60">
          <span className="text-sm font-bold">{symbol}</span>
        </div>
        {/* Measure result — floating overlay, always visible */}
        {drawMode === 'measure' && !measureResult && (
          <div className="absolute top-2 right-3 z-[5] text-[10px] bg-[#0b1120]/80 border border-blue-500/20 px-2 py-1 rounded pointer-events-none">
            {measurePoints.length === 0
              ? <span className="text-gray-400">Click first point to measure</span>
              : <span className="text-blue-400">₹{measurePoints[0].price} → click second point</span>
            }
          </div>
        )}
        {/* Persistent measure rectangle — stays after measurement */}
        {measureRect && drawMode === 'none' && (
          <div className="absolute inset-0 pointer-events-none z-[6]" style={{ overflow: 'hidden' }}>
            <div
              onClick={() => setMeasureRectSelected(s => !s)}
              className={`absolute border cursor-pointer pointer-events-auto transition-colors ${
                measureRectSelected ? 'border-blue-400 bg-blue-400/20' : 'border-blue-400/50 bg-blue-400/10 hover:bg-blue-400/15'
              }`}
              style={{
                left: Math.min(measureRect.x1, measureRect.x2),
                top: Math.min(measureRect.y1, measureRect.y2),
                width: Math.abs(measureRect.x2 - measureRect.x1),
                height: Math.abs(measureRect.y2 - measureRect.y1),
              }}>
              {/* Label */}
              <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
                <span className="text-[11px] font-mono text-blue-300 bg-[#0b1120]/90 border border-blue-500/30 px-1.5 py-0.5 rounded whitespace-nowrap">
                  {measureRect.pct} · {measureRect.bars}d
                </span>
              </div>
              {/* Delete hint when selected */}
              {measureRectSelected && (
                <div className="absolute -top-5 left-1/2 -translate-x-1/2 text-[10px] text-gray-400 whitespace-nowrap pointer-events-none">
                  Press Esc or Delete to remove
                </div>
              )}
            </div>
          </div>
        )}
        {/* Live hover rectangle while measuring */}
        {measureHover && drawMode === 'measure' && (
          <div className="absolute inset-0 pointer-events-none z-[6]" style={{ overflow: 'hidden' }}>
            {/* Shaded rectangle */}
            <div className="absolute border border-blue-400/50 bg-blue-400/10"
              style={{
                left: Math.min(measureHover.x1, measureHover.x2),
                top: Math.min(measureHover.y1, measureHover.y2),
                width: Math.abs(measureHover.x2 - measureHover.x1),
                height: Math.abs(measureHover.y2 - measureHover.y1),
              }} />
            {/* Label in center of rectangle */}
            <div className="absolute text-[11px] font-mono text-blue-300 bg-[#0b1120]/90 border border-blue-500/30 px-1.5 py-0.5 rounded whitespace-nowrap"
              style={{
                left: (Math.min(measureHover.x1, measureHover.x2) + Math.abs(measureHover.x2 - measureHover.x1) / 2),
                top: (Math.min(measureHover.y1, measureHover.y2) + Math.abs(measureHover.y2 - measureHover.y1) / 2),
                transform: 'translate(-50%, -50%)',
              }}>
              {measureHover.pct} · {measureHover.bars}d
            </div>
          </div>
        )}
        <div ref={containerRef} className="w-full h-full" />
      </div>
    </div>
  )
}

function addHL(chart: IChartApi, candles: any[], price: number, color: string): ISeriesApi<'Line'> | null {
  try {
    const data = candles.map((c: any) => ({ time: c.ts, value: price })).filter((d: any) => d.time)
    if (!data.length) return null
    const l = chart.addLineSeries({ color, lineWidth: 1, lineStyle: LineStyle.Dashed, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false })
    l.setData(data)
    return l
  } catch { return null }
}
