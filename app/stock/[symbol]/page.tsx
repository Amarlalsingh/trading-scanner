import { Metadata } from 'next'
import Link from 'next/link'

const CDN = process.env.NEXT_PUBLIC_R2_URL || 'https://trading-scanner.amarlalsingh1503.workers.dev'
async function cdn<T>(path: string): Promise<T | null> {
  try {
    const r = await fetch(`${CDN}/${path}`, { next: { revalidate: 3600 } })
    return r.ok ? r.json() : null
  } catch { return null }
}

interface CQ { quarter: string; tone: string; tone_reasoning?: string; key_quote?: string; company_summary?: string; guidance: { metric: string; target: string; timeframe: string }[]; actuals: { metric: string; value: string; yoy_change: string }[]; highlights: string[]; risks: string[]; growth_drivers?: { driver: string; category: string; impact: string }[]; prev_guidance_met?: { metric: string; guided: string; actual: string; verdict: string }[] }
interface Fund { symbol: string; sector?: string; market_cap?: number; pe?: number; roe?: number; sales_growth_ttm?: number; profit_growth_ttm?: number; rs_rank?: number }
interface Reaction { date: string; change_pct: number; vol_ratio: number }
interface ResultHist { avg_move: number; bias: string; up_ratio: string; reactions?: Reaction[] }
interface Signal { symbol: string; signal_type: string; pattern: string; confidence?: number; buy_price?: number; target_price?: number; stop_loss?: number }

interface Price { symbol: string; close: number; prev_close: number }

type Props = { params: Promise<{ symbol: string }> }

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { symbol } = await params
  const sym = decodeURIComponent(symbol).toUpperCase()
  const [allConcalls, allFunds] = await Promise.all([
    cdn<Record<string, CQ[]>>('api/concall_guidance.json'),
    cdn<Fund[]>('api/fundamentals.json'),
  ])
  const cc = allConcalls?.[sym]
  const fund = allFunds?.find(f => f.symbol === sym)
  const tone = cc?.[0]?.tone
  const sector = fund?.sector || ''
  const desc = tone
    ? `${sym} concall analysis: ${tone} tone. ${sector ? sector + ' sector. ' : ''}Result day reactions, RS rank & technical signals on ScanBreakout.`
    : `${sym} stock analysis — technical signals, result reactions & fundamentals on ScanBreakout.`
  return {
    title: `${sym} — Concall Analysis, Result Reactions & Signals | ScanBreakout`,
    description: desc,
    alternates: { canonical: `https://scanbreakout.com/stock/${sym}` },
    openGraph: { title: `${sym} Stock Analysis`, description: desc, url: `https://scanbreakout.com/stock/${sym}` },
  }
}

export default async function StockPage({ params }: Props) {
  const { symbol } = await params
  const sym = decodeURIComponent(symbol).toUpperCase()

  const [allConcalls, allFunds, allHistory, sigs, allPrices] = await Promise.all([
    cdn<Record<string, CQ[]>>('api/concall_guidance.json'),
    cdn<Fund[]>('api/fundamentals.json'),
    cdn<Record<string, ResultHist>>('api/result_history.json'),
    cdn<Signal[]>(`api/signals/${sym}.json`),
    cdn<Price[]>('api/prices.json'),
  ])

  const cc = allConcalls?.[sym]
  const fund = allFunds?.find(f => f.symbol === sym)
  const hist = allHistory?.[sym]
  const latest = cc?.[0]
  const price = allPrices?.find(p => p.symbol === sym)

  return (
    <div className="max-w-2xl mx-auto px-4 py-6 space-y-6">
      {/* Header */}
      <div>
        <div className="flex items-center gap-3 flex-wrap">
          <h1 className="text-xl font-bold">{sym}</h1>
          {price && <span className="font-mono text-lg">₹{price.close.toLocaleString('en-IN')}</span>}
          {price?.prev_close && (() => { const chg = Math.round((price.close - price.prev_close) / price.prev_close * 1000) / 10; return <span className={`font-mono text-body ${chg >= 0 ? 'text-bull' : 'text-bear'}`}>{chg >= 0 ? '+' : ''}{chg}%</span> })()}
          {fund?.sector && <span className="text-label text-[var(--text-muted)] bg-[var(--surface-light)] px-2 py-0.5 rounded">{fund.sector}</span>}
          {latest && <span className={`text-label px-2 py-0.5 rounded font-medium ${latest.tone === 'confident' ? 'bg-bull/10 text-bull' : latest.tone === 'cautious' ? 'bg-yellow-400/10 text-yellow-400' : latest.tone === 'defensive' ? 'bg-bear/10 text-bear' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'}`}>{latest.tone}</span>}
        </div>
        <div className="flex gap-4 mt-2 text-label text-[var(--text-muted)] flex-wrap">
          {fund?.market_cap && <span>MCap ₹{fund.market_cap >= 1e12 ? (fund.market_cap / 1e12).toFixed(1) + 'L Cr' : Math.round(fund.market_cap / 1e7).toLocaleString('en-IN') + ' Cr'}</span>}
          {fund?.pe && <span>PE {fund.pe}</span>}
          {fund?.roe && <span>ROE {fund.roe}%</span>}
          {fund?.rs_rank != null && <span>RS Rank <span className={fund.rs_rank >= 80 ? 'text-bull font-semibold' : fund.rs_rank <= 20 ? 'text-bear' : ''}>{fund.rs_rank}</span>/99</span>}
        </div>
        <div className="flex gap-4 mt-1 text-label text-[var(--text-muted)]">
          {fund?.sales_growth_ttm != null && <span>Revenue TTM <span className={fund.sales_growth_ttm > 0 ? 'text-bull' : 'text-bear'}>{fund.sales_growth_ttm > 0 ? '+' : ''}{fund.sales_growth_ttm}%</span></span>}
          {fund?.profit_growth_ttm != null && <span>Profit TTM <span className={fund.profit_growth_ttm > 0 ? 'text-bull' : 'text-bear'}>{fund.profit_growth_ttm > 0 ? '+' : ''}{fund.profit_growth_ttm}%</span></span>}
        </div>
        <div className="flex gap-4 mt-3">
          <Link href={`/scan?symbol=${sym}`} className="text-label text-accent hover:underline">View chart & patterns →</Link>
          <Link href={`/scan?symbol=${sym}&view=patterns`} className="text-label text-accent hover:underline">Pattern history: when it looked like this before →</Link>
        </div>
      </div>

      {/* Active signals */}
      {sigs && sigs.length > 0 && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
          <div className="text-label font-semibold text-[var(--text-muted)] uppercase tracking-wide mb-2">Active Signals</div>
          {sigs.slice(0, 3).map((s, i) => (
            <div key={i} className="flex items-center gap-3 py-1.5 text-body">
              <span className={`font-semibold ${s.signal_type === 'BUY' ? 'text-bull' : 'text-bear'}`}>{s.signal_type}</span>
              <span>{s.pattern}</span>
              {s.buy_price && <span className="font-mono text-[var(--text-muted)]">₹{s.buy_price}</span>}
              {s.target_price && <span className="font-mono text-[var(--text-muted)]">→ ₹{s.target_price}</span>}
              {s.stop_loss && <span className="font-mono text-bear/60">SL ₹{s.stop_loss}</span>}
            </div>
          ))}
          <Link href={`/scan?symbol=${sym}`} className="text-label text-accent hover:underline mt-1 inline-block">View chart →</Link>
        </div>
      )}

      {/* Result day reactions */}
      {hist && hist.reactions && hist.reactions.length > 0 && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
          <div className="text-label font-semibold text-[var(--text-muted)] uppercase tracking-wide mb-2">Result Day Reactions · {hist.bias} · avg ±{hist.avg_move}% · {hist.up_ratio} up</div>
          <div className="space-y-1">
            {hist.reactions.map((r, i) => (
              <div key={i} className="flex items-center gap-2 text-label">
                <span className="text-[var(--text-muted)] font-mono w-[72px] text-[10px]">{r.date?.slice(0, 10)}</span>
                <div className="flex-1 h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
                  <div className={`h-full rounded-full ${r.change_pct >= 0 ? 'bg-bull/50' : 'bg-bear/50'}`}
                    style={{ width: `${Math.min(Math.abs(r.change_pct) / Math.max(hist.avg_move * 2, 1) * 100, 100)}%` }} />
                </div>
                <span className={`font-mono w-[42px] text-right ${r.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}>{r.change_pct >= 0 ? '+' : ''}{r.change_pct}%</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Concall history */}
      {cc && cc.length > 0 && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3 space-y-4">
          <div className="text-label font-semibold text-[var(--text-muted)] uppercase tracking-wide">Concall History</div>

          {/* Tone trend */}
          {cc.length >= 2 && (
            <div className="flex items-center gap-2 flex-wrap">
              {[...cc].sort((a, b) => a.quarter.localeCompare(b.quarter)).map((q, i, arr) => (
                <div key={i} className="flex items-center gap-2">
                  <div className="text-center">
                    <div className={`text-label px-2 py-1 rounded font-medium ${q.tone === 'confident' ? 'bg-bull/10 text-bull' : q.tone === 'cautious' ? 'bg-yellow-400/10 text-yellow-400' : q.tone === 'defensive' ? 'bg-bear/10 text-bear' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'}`}>{q.tone}</div>
                    <div className="text-[10px] text-[var(--text-muted)] mt-0.5">{q.quarter}</div>
                  </div>
                  {i < arr.length - 1 && <span className="text-[var(--text-muted)]">→</span>}
                </div>
              ))}
            </div>
          )}

          {/* Latest quarter detail */}
          {latest && (
            <div className="space-y-3">
              {latest.company_summary && <p className="text-label text-[var(--text-muted)]">{latest.company_summary}</p>}
              {latest.key_quote && <div className="text-body italic text-[var(--text-muted)] border-l-2 border-accent/30 pl-3">&ldquo;{latest.key_quote}&rdquo;</div>}
              {latest.tone_reasoning && <p className="text-label text-[var(--text-muted)]">{latest.tone_reasoning}</p>}

              {/* Actuals */}
              {latest.actuals.length > 0 && (
                <div>
                  <div className="text-label text-[var(--text-muted)] mb-1">{latest.quarter} Numbers</div>
                  {latest.actuals.slice(0, 5).map((a, i) => (
                    <div key={i} className="flex justify-between text-label py-0.5">
                      <span className="text-[var(--text-muted)]">{a.metric}</span>
                      <span className="font-mono">{a.value} {a.yoy_change && a.yoy_change !== 'N/A' && <span className={`text-[10px] ${String(a.yoy_change).includes('+') ? 'text-bull' : String(a.yoy_change).startsWith('-') ? 'text-bear' : ''}`}>{a.yoy_change}</span>}</span>
                    </div>
                  ))}
                </div>
              )}

              {/* Guidance vs Actual */}
              {latest.prev_guidance_met && latest.prev_guidance_met.length > 0 && (
                <div>
                  <div className="text-label text-[var(--text-muted)] mb-1">Guidance Track Record</div>
                  {latest.prev_guidance_met.map((g, i) => (
                    <div key={i} className="flex items-center gap-2 text-label py-0.5">
                      <span className={g.verdict === 'beat' ? 'text-bull' : g.verdict === 'missed' ? 'text-bear' : 'text-yellow-400'}>{g.verdict === 'beat' ? '✓' : g.verdict === 'missed' ? '✗' : '~'}</span>
                      <span className="text-[var(--text-muted)] flex-1 truncate">{g.metric}</span>
                      <span className="font-mono text-[var(--text-muted)]">{g.guided}</span>
                      <span className="text-[var(--text-muted)]">→</span>
                      <span className={`font-mono ${g.verdict === 'beat' ? 'text-bull' : g.verdict === 'missed' ? 'text-bear' : ''}`}>{g.actual}</span>
                    </div>
                  ))}
                </div>
              )}

              {/* Forward guidance */}
              {latest.guidance.length > 0 && (
                <div>
                  <div className="text-label text-[var(--text-muted)] mb-1">Forward Guidance</div>
                  {latest.guidance.map((g, i) => (
                    <div key={i} className="flex gap-3 text-label py-0.5">
                      <span className="text-[var(--text-muted)] flex-1">{g.metric}</span>
                      <span className="font-mono">{g.target}</span>
                      {g.timeframe && <span className="text-[var(--text-muted)] text-[10px]">{g.timeframe}</span>}
                    </div>
                  ))}
                </div>
              )}

              {/* Highlights + Risks */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {latest.growth_drivers && latest.growth_drivers.length > 0 && (
                  <div>
                    <div className="text-label text-[var(--text-muted)] mb-1">Growth Drivers</div>
                    {latest.growth_drivers.slice(0, 4).map((d, i) => <div key={i} className="text-label text-[var(--text-muted)] py-0.5"><span className="text-bull">↗</span> {d.driver}</div>)}
                  </div>
                )}
                {latest.highlights.length > 0 && (
                  <div>
                    <div className="text-label text-[var(--text-muted)] mb-1">Highlights</div>
                    {latest.highlights.slice(0, 4).map((h, i) => <div key={i} className="text-label text-[var(--text-muted)] py-0.5"><span className="text-bull">•</span> {h}</div>)}
                  </div>
                )}
                {latest.risks.length > 0 && (
                  <div>
                    <div className="text-label text-[var(--text-muted)] mb-1">Risks</div>
                    {latest.risks.slice(0, 4).map((r, i) => <div key={i} className="text-label text-bear/70 py-0.5">⚠ {r}</div>)}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* No data fallback */}
      {!cc?.length && !sigs?.length && !hist && (
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 text-center">
          <p className="text-body text-[var(--text-muted)] mb-1">Concall analysis not yet available for {sym}</p>
          <p className="text-label text-[var(--text-muted)] opacity-60 mb-3">Analysis is added after each quarterly earnings concall</p>
          <Link href={`/scan?symbol=${sym}`} className="text-accent hover:underline text-body">View technical chart & patterns →</Link>
        </div>
      )}

      {/* Sector cross-links */}
      {fund?.sector && (() => {
        const peers = (allFunds || []).filter(f => f.sector === fund.sector && f.symbol !== sym).sort((a, b) => (b.market_cap || 0) - (a.market_cap || 0)).slice(0, 8)
        const slug = fund.sector.toLowerCase().replace(/\s+/g, '-')
        return peers.length > 0 ? (
          <div className="text-label text-[var(--text-muted)]">
            <span>More in <Link href={`/sector/${encodeURIComponent(slug)}`} className="text-accent hover:underline">{fund.sector}</Link>: </span>
            {peers.map((p, i) => <span key={p.symbol}>{i > 0 && ', '}<Link href={`/stock/${p.symbol}`} className="hover:underline hover:text-accent">{p.symbol}</Link></span>)}
          </div>
        ) : null
      })()}

      {/* JSON-LD structured data */}
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({
        '@context': 'https://schema.org',
        '@type': 'FinancialProduct',
        name: `${sym} Stock Analysis`,
        description: `Technical analysis, concall insights and result reactions for ${sym} on NSE`,
        url: `https://scanbreakout.com/stock/${sym}`,
        provider: { '@type': 'Organization', name: 'ScanBreakout', url: 'https://scanbreakout.com' },
      })}} />
    </div>
  )
}
