/**
 * Candle data fetching and aggregation utilities for StockChart.
 */
import { supabase } from '../../lib/supabase'

export type Horizon = '1W' | '1M' | '3M' | '6M' | '1Y' | '5Y' | 'ALL'
export type CandleInterval = '1D' | '1W' | '1M'

export const HORIZON_DAYS: Record<Horizon, number> = {
  '1W': 5, '1M': 22, '3M': 66, '6M': 132, '1Y': 260, '5Y': 1300, 'ALL': 50000,
}

const R2_PUBLIC_URL = process.env.NEXT_PUBLIC_R2_URL || 'https://trading-scanner.amarlalsingh1503.workers.dev'

let _cacheVersion: string | null = null
export async function getCacheVersion(): Promise<string> {
  if (_cacheVersion) return _cacheVersion
  try {
    const res = await fetch(`${R2_PUBLIC_URL}/cache_version.txt`, { cache: 'no-store' })
    if (res.ok) _cacheVersion = (await res.text()).trim()
  } catch {}
  return _cacheVersion || new Date().toISOString().slice(0, 13)
}

export function aggregateCandles(candles: any[], interval: CandleInterval) {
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

export async function fetchAllCandles(symbol: string, maxRows: number) {
  const isIndex = symbol.includes(' ') || symbol.startsWith('Nifty') || symbol.startsWith('NIFTY') || symbol === 'India VIX'
  const r2Key = isIndex
    ? `indices/${symbol.toLowerCase().replace(/ /g, '-')}.csv`
    : `candles/${symbol.toLowerCase()}.csv`

  try {
    const v = await getCacheVersion()
    const res = await fetch(`${R2_PUBLIC_URL}/${r2Key}?v=${v}`)
    if (!res.ok) throw new Error(`R2 ${res.status}`)
    const text = await res.text()
    const candles = text.trim().split('\n').slice(1).slice(-maxRows)
      .map(line => {
        const [date, open, high, low, close, volume] = line.split(',')
        return { ts: date, open: +open, high: +high, low: +low, close: +close, volume: +(volume || 0) }
      })
      .filter(c => c.ts && !isNaN(c.close))
    if (candles.length) return candles
  } catch {}

  // Fallback: Supabase indices table for index symbols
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
