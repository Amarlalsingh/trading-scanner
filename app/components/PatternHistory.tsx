'use client'
/**
 * Pattern history tab: the stock's latest candle pattern, every past time it made the most similar one,
 * and what the price did next. Step through occurrences with Older / Newer.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { createChart, IChartApi } from 'lightweight-charts'
import { fetchAllCandles } from './chart/candleData'
import { Candle, HORIZONS, PatternResult, findMatches, namedHistory } from './chart/patternMatch'

const fmtDate = (d: string) => new Date(d + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
const pct = (v: number | null | undefined, dp = 1) => v == null || !Number.isFinite(v) ? '—' : `${v >= 0 ? '+' : ''}${v.toFixed(dp)}%`
const tone = (v: number | null | undefined) => v == null ? 'text-[var(--text-muted)]' : v > 0 ? 'text-bull' : v < 0 ? 'text-bear' : ''

function useDark() {
  const [dark, setDark] = useState(false)
  useEffect(() => {
    const check = () => setDark(document.documentElement.classList.contains('dark'))
    check()
    const obs = new MutationObserver(check)
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
    return () => obs.disconnect()
  }, [])
  return dark
}

/** Small candle chart of bars [from, to], with the pattern candles [hiFrom, hiTo] drawn in amber. */
function MiniCandles({ candles, from, to, hiFrom, hiTo, height = 220 }: { candles: Candle[]; from: number; to: number; hiFrom: number; hiTo: number; height?: number }) {
  const ref = useRef<HTMLDivElement>(null)
  const dark = useDark()
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const chart: IChartApi = createChart(el, {
      width: el.clientWidth, height,
      layout: { background: { color: 'transparent' }, textColor: dark ? '#6b7280' : '#9ca3af', fontSize: 10 },
      grid: { vertLines: { visible: false }, horzLines: { color: dark ? '#1e293b55' : '#e5e7eb88' } },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.18, bottom: 0.08 } },
      timeScale: { borderVisible: false, timeVisible: false, fixLeftEdge: true, fixRightEdge: true },
      handleScroll: false, handleScale: false, crosshair: { mode: 0 },
    })
    const s = chart.addCandlestickSeries({
      upColor: '#089981', downColor: '#F23645', borderUpColor: '#089981', borderDownColor: '#F23645',
      wickUpColor: '#08998199', wickDownColor: '#F2364599', priceLineVisible: false, lastValueVisible: false,
    })
    const bars = candles.slice(from, to + 1).map((c, k) => {
      const i = from + k
      const hi = i >= hiFrom && i <= hiTo
      return hi
        ? { time: c.ts, open: c.open, high: c.high, low: c.low, close: c.close, color: '#f59e0b', borderColor: '#f59e0b', wickColor: '#f59e0b' }
        : { time: c.ts, open: c.open, high: c.high, low: c.low, close: c.close }
    })
    s.setData(bars as any)
    if (hiTo <= to) {
      s.setMarkers([{ time: candles[hiTo].ts as any, position: 'aboveBar', color: '#f59e0b', shape: 'arrowDown', text: '' }])
      s.createPriceLine({ price: candles[hiTo].close, color: '#f59e0b88', lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: '' })
    }
    chart.timeScale().fitContent()
    const ro = new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth }))
    ro.observe(el)
    return () => { ro.disconnect(); chart.remove() }
  }, [candles, from, to, hiFrom, hiTo, height, dark])
  return <div ref={ref} className="w-full" style={{ height }} />
}

export default function PatternHistory({ symbol }: { symbol: string }) {
  const [candles, setCandles] = useState<Candle[] | null>(null)
  const [err, setErr] = useState(false)
  const [n, setN] = useState(1)
  const [mode, setMode] = useState<'shape' | 'named'>('shape')
  const [order, setOrder] = useState<'similar' | 'date'>('date')
  const [h, setH] = useState<number>(10)
  const [sel, setSel] = useState(0)

  useEffect(() => {
    let live = true
    setCandles(null); setErr(false); setSel(0)
    fetchAllCandles(symbol, 50000).then(c => { if (live) { c.length ? setCandles(c) : setErr(true) } }).catch(() => live && setErr(true))
    return () => { live = false }
  }, [symbol])

  const named = useMemo(() => candles ? namedHistory(candles) : null, [candles])
  const res: PatternResult | null = useMemo(() => {
    if (!candles) return null
    if (mode === 'named' && named) return named
    return findMatches(candles, n, 20)
  }, [candles, n, mode, named])

  const list = useMemo(() => {
    if (!res) return []
    const m = [...res.matches]
    return order === 'date' ? m.sort((a, b) => b.i - a.i) : m
  }, [res, order])

  useEffect(() => { setSel(0) }, [n, mode, order, symbol])

  if (err) return <div className="p-6 text-center text-body text-[var(--text-muted)]">No price history available for {symbol}.</div>
  if (!candles || !res) return (
    <div className="p-6 flex items-center justify-center text-label text-[var(--text-muted)]">
      <div className="animate-spin rounded-full h-5 w-5 border-2 border-accent border-t-transparent mr-2" /> Searching {symbol}&rsquo;s history…
    </div>
  )

  const cur = list[Math.min(sel, list.length - 1)]
  const st = res.stats[h], bs = res.base[h]
  const winN = mode === 'named' ? res.n : n
  const upCount = Math.round(st.up / 100 * st.count)
  const lean = st.count >= 8 ? (st.up >= bs.up + 15 ? 'rose more often than usual' : st.up <= bs.up - 15 ? 'fell more often than usual' : 'did about what it usually does') : null

  return (
    <div className="h-full overflow-y-auto p-3 space-y-3">
      {/* Controls */}
      <div className="flex flex-wrap items-center gap-2 text-label">
        <div className="flex rounded-lg border border-[var(--border)] overflow-hidden">
          <button onClick={() => setMode('shape')} className={`px-2 py-1 ${mode === 'shape' ? 'bg-accent/15 text-accent font-semibold' : 'text-[var(--text-muted)]'}`}>Closest shapes</button>
          <button onClick={() => named && setMode('named')} disabled={!named}
            title={named ? '' : 'Latest candle is not a named pattern'}
            className={`px-2 py-1 border-l border-[var(--border)] ${mode === 'named' ? 'bg-accent/15 text-accent font-semibold' : 'text-[var(--text-muted)]'} disabled:opacity-40`}>
            Same pattern{named ? ` (${named.matches.length}×)` : ''}
          </button>
        </div>
        {mode === 'shape' && (
          <div className="flex items-center gap-1">
            <span className="text-[var(--text-muted)]">Candles</span>
            {[1, 2, 3, 5].map(k => (
              <button key={k} onClick={() => setN(k)} className={`w-6 py-0.5 rounded ${n === k ? 'bg-accent/15 text-accent font-semibold' : 'text-[var(--text-muted)] hover:bg-[var(--surface-light)]'}`}>{k}</button>
            ))}
          </div>
        )}
        <div className="flex items-center gap-1">
          <span className="text-[var(--text-muted)]">After</span>
          {HORIZONS.map(k => (
            <button key={k} onClick={() => setH(k)} className={`px-1.5 py-0.5 rounded ${h === k ? 'bg-accent/15 text-accent font-semibold' : 'text-[var(--text-muted)] hover:bg-[var(--surface-light)]'}`}>{k}d</button>
          ))}
        </div>
      </div>

      {/* Summary */}
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3 space-y-1.5">
        <div className="text-body">
          <span className="text-[var(--text-muted)]">Latest ({fmtDate(res.today.date)}): </span>
          <span className="font-semibold">{mode === 'named' ? res.today.name : `last ${winN} candle${winN > 1 ? 's' : ''}`}</span>
          {mode === 'shape' && res.today.name && <span className="text-[var(--text-muted)]"> · {res.today.name}</span>}
        </div>
        {st.count > 0 ? (
          <div className="text-body">
            {mode === 'named' ? `All ${res.matches.length} earlier times` : `The ${res.matches.length} most similar past patterns`}: {h} sessions later it was{' '}
            <span className="font-semibold">up {upCount} of {st.count} times ({st.up.toFixed(0)}%)</span>, median <span className={`font-mono ${tone(st.median)}`}>{pct(st.median)}</span>.
            <span className="text-[var(--text-muted)]"> Any {h} sessions for {symbol}: up {bs.up.toFixed(0)}%, median {pct(bs.median)}.</span>
            {lean && <span> So after this pattern it <span className="font-semibold">{lean}</span>.</span>}
          </div>
        ) : <div className="text-body text-[var(--text-muted)]">No earlier occurrence has {h} sessions of history after it yet.</div>}
        <div className="text-label text-[var(--text-muted)]">
          Context, not a signal: across 218 F&amp;O stocks since 2011, when most of a stock&rsquo;s closest past patterns fell, it fell next only about half the time.
        </div>
      </div>

      {/* Today vs selected occurrence */}
      {cur && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-2">
            <div className="text-label text-[var(--text-muted)] px-1">Now · {fmtDate(res.today.date)}</div>
            <MiniCandles candles={candles} from={Math.max(0, res.today.i - 40)} to={res.today.i} hiFrom={res.today.i - winN + 1} hiTo={res.today.i} />
          </div>
          <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-2">
            <div className="flex items-center gap-2 px-1 text-label">
              <button onClick={() => setSel(s => Math.min(list.length - 1, s + 1))} disabled={sel >= list.length - 1}
                className="px-2 py-0.5 rounded border border-[var(--border)] hover:bg-[var(--surface-light)] disabled:opacity-40">◀ {order === 'date' ? 'Older' : 'Next'}</button>
              <span className="flex-1 text-center">
                <span className="font-semibold">{fmtDate(cur.date)}</span>
                <span className="text-[var(--text-muted)]"> · {sel + 1}/{list.length}{mode === 'shape' ? ` · ${cur.similarity}% alike` : ''}</span>
              </span>
              <button onClick={() => setSel(s => Math.max(0, s - 1))} disabled={sel <= 0}
                className="px-2 py-0.5 rounded border border-[var(--border)] hover:bg-[var(--surface-light)] disabled:opacity-40">{order === 'date' ? 'Newer' : 'Prev'} ▶</button>
            </div>
            <MiniCandles candles={candles} from={Math.max(0, cur.i - 40)} to={Math.min(candles.length - 1, cur.i + 25)} hiFrom={cur.i - winN + 1} hiTo={cur.i} />
            <div className="flex justify-around text-label pt-1">
              {HORIZONS.map(k => (
                <span key={k}><span className="text-[var(--text-muted)]">{k}d </span><span className={`font-mono ${tone(cur.fwd[k])}`}>{pct(cur.fwd[k])}</span></span>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* All occurrences */}
      <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-2">
        <div className="flex items-center gap-2 px-1 pb-1 text-label">
          <span className="font-semibold text-[var(--text-muted)] uppercase tracking-wide">Every occurrence</span>
          {mode === 'shape' && (
            <div className="ml-auto flex rounded border border-[var(--border)] overflow-hidden">
              <button onClick={() => setOrder('date')} className={`px-2 py-0.5 ${order === 'date' ? 'bg-accent/15 text-accent' : 'text-[var(--text-muted)]'}`}>Newest first</button>
              <button onClick={() => setOrder('similar')} className={`px-2 py-0.5 border-l border-[var(--border)] ${order === 'similar' ? 'bg-accent/15 text-accent' : 'text-[var(--text-muted)]'}`}>Most alike</button>
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-1">
          {list.map((m, k) => (
            <button key={m.i} onClick={() => setSel(k)}
              className={`px-1.5 py-0.5 rounded text-label font-mono border ${k === sel ? 'border-amber-500 bg-amber-500/10' : 'border-[var(--border)] hover:bg-[var(--surface-light)]'}`}>
              {m.date.slice(2, 10)} <span className={tone(m.fwd[h])}>{pct(m.fwd[h], 0)}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
