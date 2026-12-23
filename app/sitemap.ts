import { MetadataRoute } from 'next'

const CDN = process.env.NEXT_PUBLIC_R2_URL || 'https://trading-scanner.amarlalsingh1503.workers.dev'
const BASE = 'https://scanbreakout.com'

export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const [funds, concalls] = await Promise.all([
    fetch(`${CDN}/api/fundamentals.json`, { next: { revalidate: 86400 } }).then(r => r.ok ? r.json() : []),
    fetch(`${CDN}/api/concall_guidance.json`, { next: { revalidate: 86400 } }).then(r => r.ok ? r.json() : {}),
  ])

  const sectorSet = new Set<string>()
  for (const f of funds) if (f.sector) sectorSet.add(f.sector)
  const sectors = Array.from(sectorSet)

  const concallMap = concalls as Record<string, unknown>
  const pages: MetadataRoute.Sitemap = [
    { url: BASE, changeFrequency: 'daily', priority: 1.0 },
    { url: `${BASE}/scan`, changeFrequency: 'daily', priority: 0.9 },
    { url: `${BASE}/ipo`, changeFrequency: 'daily', priority: 0.8 },
    { url: `${BASE}/market`, changeFrequency: 'daily', priority: 0.8 },
    { url: `${BASE}/investing`, changeFrequency: 'daily', priority: 0.8 },
  ]

  for (const s of sectors) {
    pages.push({ url: `${BASE}/sector/${encodeURIComponent(s.toLowerCase().replace(/\s+/g, '-'))}`, changeFrequency: 'weekly', priority: 0.7 })
  }

  for (const f of funds) {
    const hasConcall = !!concallMap[f.symbol]
    pages.push({
      url: `${BASE}/stock/${f.symbol}`,
      changeFrequency: hasConcall ? 'weekly' : 'monthly',
      priority: hasConcall ? 0.7 : 0.4,
    })
  }

  return pages
}
