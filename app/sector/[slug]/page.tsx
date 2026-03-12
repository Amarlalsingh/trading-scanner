import { Metadata } from 'next'
import Link from 'next/link'

const CDN = process.env.NEXT_PUBLIC_R2_URL || 'https://trading-scanner.amarlalsingh1503.workers.dev'
async function cdn<T>(path: string): Promise<T | null> {
  try { const r = await fetch(`${CDN}/${path}`, { next: { revalidate: 3600 } }); return r.ok ? r.json() : null } catch { return null }
}

interface Fund { symbol: string; sector?: string; market_cap?: number; pe?: number; roe?: number; sales_growth_ttm?: number; profit_growth_ttm?: number; rs_rank?: number }
interface CQ { quarter: string; tone: string }
interface Price { symbol: string; close: number; prev_close: number }

type Props = { params: Promise<{ slug: string }> }

function slugToSector(slug: string, sectors: string[]): string | null {
  const decoded = decodeURIComponent(slug)
  return sectors.find(s => s.toLowerCase().replace(/\s+/g, '-') === decoded) || null
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params
  const funds = await cdn<Fund[]>('api/fundamentals.json')
  const sectors = Array.from(new Set((funds || []).map(f => f.sector).filter(Boolean) as string[]))
  const sector = slugToSector(slug, sectors)
  if (!sector) return { title: 'Sector Not Found | ScanBreakout' }
  const count = funds!.filter(f => f.sector === sector).length
  return {
    title: `${sector} Stocks — ${count} NSE Stocks Analysis | ScanBreakout`,
    description: `Analysis of ${count} ${sector} stocks on NSE. Concall insights, technical signals, result day reactions & fundamentals.`,
    alternates: { canonical: `https://scanbreakout.com/sector/${slug}` },
  }
}

export default async function SectorPage({ params }: Props) {
  const { slug } = await params
  const [allFunds, allConcalls, allPrices] = await Promise.all([
    cdn<Fund[]>('api/fundamentals.json'),
    cdn<Record<string, CQ[]>>('api/concall_guidance.json'),
    cdn<Price[]>('api/prices.json'),
  ])
  const sectors = Array.from(new Set((allFunds || []).map(f => f.sector).filter(Boolean) as string[]))
  const sector = slugToSector(slug, sectors)

  if (!sector) return <div className="max-w-2xl mx-auto px-4 py-10 text-center"><h1 className="text-xl font-bold mb-2">Sector not found</h1><Link href="/market" className="text-accent hover:underline">← Back to Market</Link></div>

  const priceMap = new Map((allPrices || []).map(p => [p.symbol, p]))
  const stocks = (allFunds || [])
    .filter(f => f.sector === sector)
    .sort((a, b) => (b.market_cap || 0) - (a.market_cap || 0))

  return (
    <div className="max-w-2xl mx-auto px-4 py-6 space-y-4">
      <div>
        <Link href="/market" className="text-label text-accent hover:underline">← Market</Link>
        <h1 className="text-xl font-bold mt-1">{sector}</h1>
        <p className="text-label text-[var(--text-muted)]">{stocks.length} stocks on NSE</p>
      </div>

      {/* Sector links */}
      <div className="flex flex-wrap gap-1.5">
        {sectors.sort().map(s => (
          <Link key={s} href={`/sector/${encodeURIComponent(s.toLowerCase().replace(/\s+/g, '-'))}`}
            className={`text-[10px] px-2 py-0.5 rounded-full border ${s === sector ? 'border-accent text-accent bg-accent/10' : 'border-[var(--border)] text-[var(--text-muted)] hover:border-accent/50'}`}>
            {s}
          </Link>
        ))}
      </div>

      {/* Stock list */}
      <div className="space-y-0.5">
        {stocks.map(f => {
          const p = priceMap.get(f.symbol)
          const chg = p?.prev_close ? Math.round((p.close - p.prev_close) / p.prev_close * 1000) / 10 : null
          const hasConcall = !!allConcalls?.[f.symbol]
          return (
            <Link key={f.symbol} href={`/stock/${f.symbol}`}
              className="flex items-center gap-3 py-2 px-2 rounded-lg hover:bg-[var(--surface-light)] transition-colors">
              <span className="font-semibold text-body w-[120px] truncate">{f.symbol}</span>
              {p && <span className="font-mono text-label w-[70px] text-right">₹{p.close.toLocaleString('en-IN')}</span>}
              {chg !== null && <span className={`font-mono text-label w-[50px] text-right ${chg >= 0 ? 'text-bull' : 'text-bear'}`}>{chg >= 0 ? '+' : ''}{chg}%</span>}
              <span className="flex-1" />
              {f.rs_rank != null && <span className={`text-[10px] font-mono ${f.rs_rank >= 80 ? 'text-bull' : f.rs_rank <= 20 ? 'text-bear' : 'text-[var(--text-muted)]'}`}>RS {f.rs_rank}</span>}
              {hasConcall && <span className="text-[10px] text-accent">📊</span>}
              {f.market_cap && <span className="text-[10px] text-[var(--text-muted)] w-[60px] text-right">{f.market_cap >= 1e12 ? (f.market_cap / 1e12).toFixed(1) + 'L Cr' : Math.round(f.market_cap / 1e7).toLocaleString('en-IN') + ' Cr'}</span>}
            </Link>
          )
        })}
      </div>

      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({
        '@context': 'https://schema.org', '@type': 'ItemList', name: `${sector} Stocks`,
        numberOfItems: stocks.length,
        itemListElement: stocks.slice(0, 20).map((f, i) => ({
          '@type': 'ListItem', position: i + 1, url: `https://scanbreakout.com/stock/${f.symbol}`, name: f.symbol,
        })),
      })}} />
    </div>
  )
}
