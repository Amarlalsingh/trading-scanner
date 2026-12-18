/**
 * Candlestick pattern history: find the past bars where this stock made a candle pattern most like its latest one,
 * and what the price did afterwards.
 *
 * Shape of each candle is measured in ATR units (body, upper wick, lower wick, gap from the previous close), so a
 * pattern from 2014 at ₹300 compares fairly with one today at ₹4,000. Two context terms are added: where the close
 * sits against its 20-day average and inside its 20-day range, so a doji after a rally matches a doji after a rally.
 */

export interface Candle { ts: string; open: number; high: number; low: number; close: number; volume: number }

export interface Match {
  i: number            // index of the last candle of the matched window
  date: string
  distance: number     // 0 = identical shape
  similarity: number   // 0..100, for display
  fwd: Record<number, number | null>   // % change from the match's close after h sessions (null = not yet known)
  name: string | null
}

export interface PatternResult {
  n: number
  today: { i: number; date: string; name: string | null }
  matches: Match[]                          // best matches, closest first
  stats: Record<number, { count: number; up: number; median: number; mean: number }>
  base: Record<number, { up: number; median: number }>   // all windows of this stock, for comparison
}

export const HORIZONS = [1, 5, 10, 20] as const
const BREAK = 0.35   // a >35% jump between sessions is treated as a split/data break, not a real move

function atrSeries(c: Candle[]): number[] {
  const out: number[] = new Array(c.length).fill(NaN)
  let a = NaN
  for (let i = 1; i < c.length; i++) {
    const pc = c[i - 1].close
    const tr = Math.max(c[i].high - c[i].low, Math.abs(c[i].high - pc), Math.abs(c[i].low - pc))
    a = isNaN(a) ? tr : a + (tr - a) / 14
    if (i + 1 < c.length) out[i + 1] = a      // ATR known at the previous close
  }
  return out
}

const clip = (x: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, x))

/** Name the candle (or 2-candle) pattern ending at bar i, with the trend it came after. */
export function nameAt(c: Candle[], i: number): string | null {
  if (i < 21) return null
  const k = c[i], p = c[i - 1]
  const rng = k.high - k.low || 1e-9
  const body = Math.abs(k.close - k.open)
  const up = k.high - Math.max(k.open, k.close), lo = Math.min(k.open, k.close) - k.low
  let name: string | null = null
  if (k.close > k.open && p.close < p.open && k.close >= p.open && k.open <= p.close) name = 'Bullish engulfing'
  else if (k.close < k.open && p.close > p.open && k.close <= p.open && k.open >= p.close) name = 'Bearish engulfing'
  else if (body <= 0.1 * rng) name = 'Doji'
  else if (lo >= 2 * body && up <= 0.3 * body + 0.1 * rng) name = 'Hammer'
  else if (up >= 2 * body && lo <= 0.3 * body + 0.1 * rng) name = 'Shooting star'
  else if (body >= 0.9 * rng) name = k.close > k.open ? 'Bullish marubozu' : 'Bearish marubozu'
  else if (k.high < p.high && k.low > p.low) name = 'Inside bar'
  if (!name) return null
  let s = 0
  for (let j = i - 19; j <= i; j++) s += c[j].close
  const chg = k.close / c[i - 10].close - 1
  const ctx = k.close > s / 20 && chg > 0.02 ? ' after a rise' : k.close < s / 20 && chg < -0.02 ? ' after a fall' : ''
  return name + ctx
}

function median(xs: number[]): number {
  if (!xs.length) return NaN
  const s = [...xs].sort((a, b) => a - b), m = s.length >> 1
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2
}

export function findMatches(c: Candle[], n = 1, k = 20, endIdx = c.length - 1): PatternResult | null {
  if (c.length < 120 || endIdx < 60) return null
  const atr = atrSeries(c)
  const L = c.length
  const broken: boolean[] = c.map((x, i) => i > 0 && (Math.abs(x.open / c[i - 1].close - 1) > BREAK || Math.abs(x.close / c[i - 1].close - 1) > BREAK))
  // per-candle shape features
  const F: number[][] = c.map((x, i) => {
    const a = atr[i]
    if (!(a > 0) || i === 0) return [NaN, NaN, NaN, NaN]
    return [
      clip((x.close - x.open) / a, -4, 4),
      clip((x.high - Math.max(x.open, x.close)) / a, 0, 4),
      clip((Math.min(x.open, x.close) - x.low) / a, 0, 4),
      clip((x.open - c[i - 1].close) / a, -4, 4),
    ]
  })
  const ctx: number[][] = c.map((x, i) => {
    if (i < 20 || !(atr[i] > 0)) return [NaN, NaN]
    let s = 0, hh = -Infinity, ll = Infinity
    for (let j = i - 19; j <= i; j++) { s += c[j].close; hh = Math.max(hh, c[j].high); ll = Math.min(ll, c[j].low) }
    return [clip((x.close - s / 20) / atr[i], -6, 6) * 0.5, ((x.close - ll) / (hh - ll + 1e-9) - 0.5) * 2]
  })
  const vec = (i: number): number[] | null => {
    if (i - n + 1 < 21) return null
    const v: number[] = []
    for (let j = i - n + 1; j <= i; j++) { if (broken[j]) return null; v.push(...F[j]) }
    v.push(...ctx[i])
    return v.every(Number.isFinite) ? v : null
  }
  const target = vec(endIdx)
  if (!target) return null

  const fwdAt = (i: number, h: number): number | null => {
    if (i + h > endIdx) return null
    for (let j = i + 1; j <= i + h; j++) if (broken[j]) return null
    return (c[i + h].close / c[i].close - 1) * 100
  }

  const cand: { i: number; d: number }[] = []
  for (let i = 21; i <= endIdx - n; i++) {
    const v = vec(i)
    if (!v) continue
    let d = 0
    for (let q = 0; q < v.length; q++) d += (v[q] - target[q]) ** 2
    cand.push({ i, d: Math.sqrt(d) })
  }
  cand.sort((a, b) => a.d - b.d)
  const gap = Math.max(n, 5)
  const picked: { i: number; d: number }[] = []
  for (const x of cand) {
    if (picked.every(p => Math.abs(p.i - x.i) >= gap)) picked.push(x)
    if (picked.length >= k) break
  }
  const scale = Math.sqrt(target.length) * 1.5
  const matches: Match[] = picked.map(p => ({
    i: p.i, date: c[p.i].ts, distance: p.d,
    similarity: Math.round(100 * Math.max(0, 1 - p.d / scale)),
    fwd: Object.fromEntries(HORIZONS.map(h => [h, fwdAt(p.i, h)])),
    name: nameAt(c, p.i),
  }))
  const stats: PatternResult['stats'] = {}
  const base: PatternResult['base'] = {}
  for (const h of HORIZONS) {
    const xs = matches.map(m => m.fwd[h]).filter((v): v is number => v != null)
    stats[h] = { count: xs.length, up: xs.length ? xs.filter(v => v > 0).length / xs.length * 100 : NaN, median: median(xs), mean: xs.reduce((a, b) => a + b, 0) / (xs.length || 1) }
    const all: number[] = []
    for (let i = 21; i <= endIdx - h; i++) { const v = fwdAt(i, h); if (v != null) all.push(v) }
    base[h] = { up: all.length ? all.filter(v => v > 0).length / all.length * 100 : NaN, median: median(all) }
  }
  return { n, today: { i: endIdx, date: c[endIdx].ts, name: nameAt(c, endIdx) }, matches, stats, base }
}

/** Every earlier bar where the stock made the same named pattern (e.g. "Doji after a rise"), newest first. */
export function namedHistory(c: Candle[], endIdx = c.length - 1): PatternResult | null {
  const name = nameAt(c, endIdx)
  if (!name || c.length < 120) return null
  const broken: boolean[] = c.map((x, i) => i > 0 && (Math.abs(x.open / c[i - 1].close - 1) > BREAK || Math.abs(x.close / c[i - 1].close - 1) > BREAK))
  const fwdAt = (i: number, h: number): number | null => {
    if (i + h > endIdx) return null
    for (let j = i + 1; j <= i + h; j++) if (broken[j]) return null
    return (c[i + h].close / c[i].close - 1) * 100
  }
  const matches: Match[] = []
  for (let i = endIdx - 1; i >= 21; i--) {
    if (broken[i] || nameAt(c, i) !== name) continue
    matches.push({ i, date: c[i].ts, distance: 0, similarity: 100, fwd: Object.fromEntries(HORIZONS.map(h => [h, fwdAt(i, h)])), name })
  }
  const stats: PatternResult['stats'] = {}
  const base: PatternResult['base'] = {}
  for (const h of HORIZONS) {
    const xs = matches.map(m => m.fwd[h]).filter((v): v is number => v != null)
    stats[h] = { count: xs.length, up: xs.length ? xs.filter(v => v > 0).length / xs.length * 100 : NaN, median: median(xs), mean: xs.reduce((a, b) => a + b, 0) / (xs.length || 1) }
    const all: number[] = []
    for (let i = 21; i <= endIdx - h; i++) { const v = fwdAt(i, h); if (v != null) all.push(v) }
    base[h] = { up: all.length ? all.filter(v => v > 0).length / all.length * 100 : NaN, median: median(all) }
  }
  return { n: name.includes('engulfing') ? 2 : 1, today: { i: endIdx, date: c[endIdx].ts, name }, matches, stats, base }
}
