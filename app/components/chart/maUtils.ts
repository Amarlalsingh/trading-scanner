/**
 * Moving average computation utilities for StockChart.
 */

export const DEFAULT_PERIODS = [10, 20, 50, 100, 200]

export const SMA_COLORS: Record<number, string> = {
  10: '#f59e0b', 20: '#3b82f6', 50: '#a855f7', 100: '#ec4899', 200: '#14b8a6',
}
export const EMA_COLORS: Record<number, string> = {
  10: '#fde68a', 20: '#93c5fd', 50: '#c084fc', 200: '#5eead4', 100: '#f9a8d4',
}

export interface MAConfig {
  enabled: boolean
  periods: Record<number, { on: boolean; color: string }>
}

export function defaultMAConfig(type: 'SMA' | 'EMA'): MAConfig {
  const colors = type === 'SMA' ? SMA_COLORS : EMA_COLORS
  const periods: Record<number, { on: boolean; color: string }> = {}
  if (type === 'EMA') {
    DEFAULT_PERIODS.forEach(p => { periods[p] = { on: [10, 20, 50, 200].includes(p), color: colors[p] } })
    return { enabled: true, periods }
  }
  DEFAULT_PERIODS.forEach(p => { periods[p] = { on: p === 20, color: colors[p] } })
  return { enabled: false, periods }
}

export function loadMAConfig(type: 'SMA' | 'EMA'): MAConfig {
  try {
    const raw = localStorage.getItem(`ma_${type}`)
    if (raw) return JSON.parse(raw)
  } catch {}
  return defaultMAConfig(type)
}

export function saveMAConfig(type: 'SMA' | 'EMA', cfg: MAConfig) {
  localStorage.setItem(`ma_${type}`, JSON.stringify(cfg))
}

export function computeSMA(closes: number[], period: number): (number | null)[] {
  const out: (number | null)[] = []
  let sum = 0
  for (let i = 0; i < closes.length; i++) {
    sum += closes[i]
    if (i >= period) sum -= closes[i - period]
    out.push(i >= period - 1 ? Math.round((sum / period) * 100) / 100 : null)
  }
  return out
}

export function computeEMA(closes: number[], period: number): (number | null)[] {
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
