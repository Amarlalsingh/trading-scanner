'use client'
import { useState, useEffect } from 'react'
import { fetchCDN } from '../lib/cdn'
import { supabase } from '../lib/supabase'
import Link from 'next/link'
import FadeIn from '../components/FadeIn'

interface Stock { symbol: string; name: string }
interface Portfolio { increase: Stock[]; new: Stock[]; hold: Stock[]; trim: Stock[]; eliminate: Stock[]; updated: string }
interface Fund { symbol: string; sales_growth_ttm?: number; profit_growth_ttm?: number; opm_latest?: number; opm_expanding?: boolean; roe_latest?: number; roe_improving?: boolean; sales_growth_3y?: number; profit_growth_3y?: number; pe_ratio?: number; market_cap?: number; fundamental_score?: number; sector?: string; eps?: number }
interface Concall { quarter: string; tone: string; key_quote?: string; guidance: { metric: string; target: string; timeframe: string }[]; actuals: { metric: string; value: string; yoy_change: string }[]; highlights: string[]; risks: string[] }

const CATEGORIES = [
  { key: 'increase', label: '📈 Increased Allocation', color: 'text-bull', bg: 'bg-bull/10' },
  { key: 'new', label: '🆕 New Entry', color: 'text-accent', bg: 'bg-accent/10' },
  { key: 'hold', label: '✋ Hold', color: 'text-[var(--text)]', bg: 'bg-[var(--surface-light)]' },
  { key: 'trim', label: '✂️ Trim', color: 'text-yellow-400', bg: 'bg-yellow-400/10' },
  { key: 'eliminate', label: '❌ Eliminate', color: 'text-bear', bg: 'bg-bear/10' },
] as const

function formatMcap(v: number) {
  const cr = v / 1e7
  return cr >= 100000 ? `₹${(cr/100000).toFixed(1)}L Cr` : `₹${cr.toLocaleString('en-IN', {maximumFractionDigits: 0})} Cr`
}

function GrowthBadge({ val, label }: { val: number | undefined; label: string }) {
  if (val == null) return null
  return <span className={`font-mono text-label ${val > 0 ? 'text-bull' : val < 0 ? 'text-bear' : 'text-[var(--text-muted)]'}`}>{label} {val > 0 ? '+' : ''}{val}%</span>
}

export default function PortfolioPage() {
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null)
  const [funds, setFunds] = useState<Map<string, Fund>>(new Map())
  const [concalls, setConcalls] = useState<Record<string, Concall[]>>({})
  const [expanded, setExpanded] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    const fetchData = async () => {
      try {
        // Try to fetch portfolio from Supabase first
        const supabaseResult = await supabase.from('market_cache').select('data').eq('sector', '_portfolio').limit(1)
        let portfolio: Portfolio | null = supabaseResult.data?.[0]?.data as Portfolio
        
        // If not found in Supabase, try CDN
        if (!portfolio) {
          try {
            const marketData = await fetchCDN<{sector: string; data: any}[]>('api/market.json')
            portfolio = marketData.find(r => r.sector === '_portfolio')?.data as Portfolio || null
          } catch (cdnError) {
            portfolio = null
          }
        }
        
        const [fundList, cc] = await Promise.all([
          fetchCDN<Fund[]>('api/fundamentals.json').catch(() => []),
          fetchCDN<Record<string, Concall[]>>('api/concall_guidance.json').catch(() => ({})),
        ])
        
        setPortfolio(portfolio)
        const fm = new Map<string, Fund>()
        for (const f of fundList) fm.set(f.symbol, f)
        setFunds(fm)
        setConcalls(cc)
        setLoading(false)
      } catch (error) {
        console.error('Error fetching portfolio data:', error)
        setLoading(false)
      }
    }
    
    fetchData()
  }, [])

  if (loading) return <div className="flex items-center justify-center h-[60vh] text-[var(--text-muted)]">Loading...</div>
  if (!portfolio) return <div className="flex items-center justify-center h-[60vh] text-[var(--text-muted)]">No portfolio data</div>

  const allSymbols = [...portfolio.increase, ...portfolio.new, ...portfolio.hold, ...portfolio.trim, ...portfolio.eliminate]

  return (
    <div className="max-w-5xl mx-auto px-4 py-6">
      <div className="flex items-center gap-3 mb-6">
        <h1 className="text-xl font-bold">Portfolio</h1>
        <span className="text-label text-[var(--text-muted)]">{allSymbols.length} stocks · Updated {portfolio.updated}</span>
        <Link href="/scan" className="ml-auto text-label text-accent hover:underline">← Scanner</Link>
      </div>

      {CATEGORIES.map(cat => {
        const stocks = portfolio[cat.key as keyof Portfolio] as Stock[]
        if (!stocks?.length) return null
        return (
          <FadeIn key={cat.key}>
            <div className="mb-6">
              <div className={`flex items-center gap-2 px-3 py-2 rounded-t-lg ${cat.bg}`}>
                <span className={`font-semibold text-body ${cat.color}`}>{cat.label}</span>
                <span className="text-label text-[var(--text-muted)]">{stocks.length}</span>
              </div>
              <div className="border border-[var(--border)] border-t-0 rounded-b-lg divide-y divide-[var(--border)]">
                {stocks.map(s => {
                  const f = funds.get(s.symbol)
                  const cc = concalls[s.symbol]
                  const isExpanded = expanded === s.symbol
                  return (
                    <div key={s.symbol}>
                      <div onClick={() => setExpanded(isExpanded ? null : s.symbol)}
                        className="flex items-center gap-3 px-3 py-2 cursor-pointer hover:bg-[var(--surface-light)]/50 transition">
                        <Link href={`/scan?symbol=${s.symbol}`} onClick={e => e.stopPropagation()}
                          className="font-semibold text-body text-accent hover:underline min-w-[90px]">{s.symbol}</Link>
                        <span className="text-label text-[var(--text-muted)] truncate hidden sm:block">{s.name}</span>
                        <div className="flex items-center gap-3 ml-auto flex-shrink-0">
                          <GrowthBadge val={f?.sales_growth_ttm} label="S" />
                          <GrowthBadge val={f?.profit_growth_ttm} label="P" />
                          {f?.opm_latest != null && <span className="font-mono text-label text-[var(--text-muted)]">OPM {f.opm_latest}%{f.opm_expanding ? '↑' : ''}</span>}
                          {f?.pe_ratio != null && <span className="font-mono text-label text-[var(--text-muted)]">PE {f.pe_ratio}</span>}
                          {f?.fundamental_score != null && f.fundamental_score > 0 && (
                            <span className={`font-mono text-label font-bold ${f.fundamental_score >= 4 ? 'text-bull' : ''}`}>F{f.fundamental_score}</span>
                          )}
                          <span className={`text-[var(--text-muted)] text-body transition ${isExpanded ? 'rotate-180' : ''}`}>▾</span>
                        </div>
                      </div>
                      {isExpanded && (
                        <div className="px-3 py-3 bg-[var(--surface-light)]/30 space-y-3">
                          {/* Fundamentals grid */}
                          {f && (
                            <div className="grid grid-cols-3 sm:grid-cols-5 gap-x-4 gap-y-2 text-body">
                              {f.market_cap != null && <div><span className="text-[var(--text-muted)] text-label">MCap</span><br/><span className="font-mono">{formatMcap(f.market_cap)}</span></div>}
                              {f.pe_ratio != null && <div><span className="text-[var(--text-muted)] text-label">PE</span><br/><span className="font-mono">{f.pe_ratio}</span></div>}
                              {f.sales_growth_ttm != null && <div><span className="text-[var(--text-muted)] text-label">Sales TTM</span><br/><span className={`font-mono ${f.sales_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{f.sales_growth_ttm}%</span></div>}
                              {f.profit_growth_ttm != null && <div><span className="text-[var(--text-muted)] text-label">Profit TTM</span><br/><span className={`font-mono ${f.profit_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{f.profit_growth_ttm}%</span></div>}
                              {f.opm_latest != null && <div><span className="text-[var(--text-muted)] text-label">OPM</span><br/><span className="font-mono">{f.opm_latest}%{f.opm_expanding ? ' ↑' : ''}</span></div>}
                              {f.roe_latest != null && <div><span className="text-[var(--text-muted)] text-label">RoE</span><br/><span className="font-mono">{f.roe_latest}%{f.roe_improving ? ' ↑' : ''}</span></div>}
                              {f.sales_growth_3y != null && <div><span className="text-[var(--text-muted)] text-label">Sales 3Y</span><br/><span className="font-mono">{f.sales_growth_3y}%</span></div>}
                              {f.profit_growth_3y != null && <div><span className="text-[var(--text-muted)] text-label">Profit 3Y</span><br/><span className="font-mono">{f.profit_growth_3y}%</span></div>}
                              {f.eps && <div><span className="text-[var(--text-muted)] text-label">EPS</span><br/><span className="font-mono">₹{f.eps}</span></div>}
                              {f.sector && <div><span className="text-[var(--text-muted)] text-label">Sector</span><br/><span>{f.sector}</span></div>}
                            </div>
                          )}
                          {/* Growth acceleration indicator */}
                          {f?.sales_growth_ttm != null && f?.sales_growth_3y != null && (
                            <div className={`text-label px-2 py-1 rounded ${
                              f.sales_growth_ttm > f.sales_growth_3y ? 'bg-bull/10 text-bull' :
                              f.sales_growth_ttm < f.sales_growth_3y * 0.7 ? 'bg-bear/10 text-bear' :
                              'bg-[var(--surface-light)] text-[var(--text-muted)]'
                            }`}>
                              {f.sales_growth_ttm > f.sales_growth_3y
                                ? `⚡ Growth accelerating — TTM ${f.sales_growth_ttm}% vs 3Y avg ${f.sales_growth_3y}%`
                                : f.sales_growth_ttm < f.sales_growth_3y * 0.7
                                ? `⚠ Growth decelerating — TTM ${f.sales_growth_ttm}% vs 3Y avg ${f.sales_growth_3y}%`
                                : `→ Growth steady — TTM ${f.sales_growth_ttm}% vs 3Y avg ${f.sales_growth_3y}%`}
                            </div>
                          )}
                          {/* Latest concall */}
                          {cc && cc.length > 0 && (
                            <div className="space-y-2">
                              <div className="text-label font-semibold text-[var(--text-muted)]">Latest Concall — {cc[0].quarter}</div>
                              <div className="flex items-center gap-2">
                                <span className={`px-1.5 py-0.5 rounded text-label font-bold ${
                                  cc[0].tone === 'confident' ? 'bg-bull/15 text-bull' :
                                  cc[0].tone === 'cautious' ? 'bg-yellow-500/15 text-yellow-400' :
                                  cc[0].tone === 'defensive' ? 'bg-bear/15 text-bear' :
                                  'bg-[var(--surface-light)] text-[var(--text-muted)]'
                                }`}>{cc[0].tone}</span>
                              </div>
                              {cc[0].key_quote && (
                                <div className="text-body italic text-[var(--text-muted)] border-l-2 border-[var(--border)] pl-2">"{cc[0].key_quote}"</div>
                              )}
                              {cc[0].guidance.length > 0 && (
                                <div>
                                  <div className="text-label text-[var(--text-muted)] mb-1">Guidance</div>
                                  {cc[0].guidance.map((g, i) => (
                                    <div key={i} className="text-body">{g.metric}: <span className="font-mono text-accent">{g.target}</span> <span className="text-[var(--text-muted)]">({g.timeframe})</span></div>
                                  ))}
                                </div>
                              )}
                              {cc[0].highlights.length > 0 && (
                                <div>
                                  <div className="text-label text-[var(--text-muted)] mb-1">Highlights</div>
                                  {cc[0].highlights.map((h, i) => <div key={i} className="text-body text-[var(--text-muted)]">• {h}</div>)}
                                </div>
                              )}
                              {cc[0].risks.length > 0 && (
                                <div>
                                  <div className="text-label text-[var(--text-muted)] mb-1">Risks</div>
                                  {cc[0].risks.map((r, i) => <div key={i} className="text-body text-bear/80">• {r}</div>)}
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            </div>
          </FadeIn>
        )
      })}
    </div>
  )
}
