const R2_URL = process.env.NEXT_PUBLIC_R2_URL || 'https://trading-scanner.amarlalsingh1503.workers.dev'

let _cacheVersion: string | null = null

async function getCacheVersion(): Promise<string> {
  if (_cacheVersion) return _cacheVersion
  try {
    const res = await fetch(`${R2_URL}/cache_version.txt`, { cache: 'no-store' })
    _cacheVersion = (await res.text()).trim()
  } catch {
    _cacheVersion = '0'
  }
  return _cacheVersion
}

export async function fetchCDN<T>(path: string): Promise<T> {
  const v = await getCacheVersion()
  const res = await fetch(`${R2_URL}/${path}?v=${v}`)
  if (!res.ok) throw new Error(`CDN fetch failed: ${path}`)
  return res.json()
}

export async function fetchSymbolSignals(symbol: string): Promise<any[]> {
  try {
    // Try per-symbol signal file first
    return await fetchCDN<any[]>(`api/signals/${symbol}.json`)
  } catch {
    // Fall back to loading all signals and filtering client-side
    const allSignals = await fetchCDN<any[]>('api/signals.json')
    return allSignals.filter(s => s.symbol === symbol)
  }
}
