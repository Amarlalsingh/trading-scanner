'use client'

import { useState, useEffect, useCallback, useRef, Suspense, Component, ReactNode } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import Link from 'next/link'
import { PAYWALL_ENABLED, PLANS } from '../lib/paywall'
import { supabase } from '../lib/supabase'
import { fetchCDN } from '../lib/cdn'
import { usePrefs } from '../lib/prefs'
import StockChart from '../components/StockChart'
import { StarIcon } from '@heroicons/react/24/solid'
import { StarIcon as StarOutline } from '@heroicons/react/24/outline'
import { SIGNAL_COLORS, STATUS_COLORS, STATUS_BORDER, patternDisplayName, signalGrade } from '../lib/constants'
import AnimatedNumber from '../components/AnimatedNumber'
import FadeIn from '../components/FadeIn'

interface StockRow {
  symbol: string
  score: number | null
  signal: string | null
  insight_code: string | null
  price: number | null
  change_pct: number | null
  status: string | null
  surfer_status: string | null
  is_surfer: boolean
  urgency: number
  market_cap: number | null
  pe_ratio: number | null
  fundamental_score: number | null
}

function confidenceSummary(c: any, signalType?: string): string {
  if (!c) return ''
  const parts: string[] = []
  const isBuy = signalType === 'BUY'
  const r = c.trend_template_rules
  if (r) {
    if (r['5_above_50'] && r['1_above_150_200'] && r['4_50_above_150_200']) parts.push(isBuy ? 'Above all key SMAs ✓' : 'Above all SMAs — late to sell?')
    else if (r['5_above_50']) parts.push(isBuy ? 'Above 50 SMA' : 'Still above 50 SMA')
    else parts.push(isBuy ? 'Below 50 SMA ⚠' : 'Below 50 SMA ✓')
    if (r['3_200_trending_up']) parts.push(isBuy ? '200 SMA rising ✓' : '200 SMA still rising')
  }
  if (c.pct_from_high != null) parts.push(`${Math.abs(c.pct_from_high)}% from 52W high`)
  if (c.volume_ratio > 1.5) parts.push(isBuy ? `Vol ${c.volume_ratio}x ✓` : `Vol ${c.volume_ratio}x — selling pressure`)
  else if (c.volume_declining) parts.push(isBuy ? 'Vol drying up ✓' : 'Vol drying up')
  else if (c.volume_ratio != null && c.volume_ratio < 0.8) parts.push(isBuy ? 'Low volume ⚠' : 'Low volume')
  if (c.rsi != null) {
    const rsi = c.rsi
    if (isBuy) parts.push(rsi > 70 ? `RSI ${rsi} overbought ⚠` : `RSI ${rsi} ✓`)
    else parts.push(rsi < 30 ? `RSI ${rsi} oversold ⚠` : `RSI ${rsi}`)
  }
  if (c.delivery_strong) parts.push('Strong delivery ✓')
  return parts.join(' · ')
}

interface SignalDetail {
  pattern: string
  signal_type: string
  confidence: number | null
  buy_price: number | null
  stop_loss: number | null
  target_price: number | null
  risk_reward: number | null
  detected_on: string
  confirmations: any
  drawing: any
}

function useWatchlist() {
  const [list, setList] = useState<string[]>([])
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    // RLS handles scoping: returns user's watchlist + global default
    supabase.from('watchlist').select('symbol').then(({ data }) => {
      setList(data?.map(r => r.symbol) || [])
      setLoaded(true)
    })
  }, [])

  const toggle = useCallback(async (sym: string) => {
    const { data: { user } } = await supabase.auth.getUser()
    if (!user) {
      import('next-auth/react').then(m => m.signIn('google'))
      return
    }
    setList(prev => {
      if (prev.includes(sym)) {
        supabase.from('watchlist').delete().eq('symbol', sym).eq('user_id', user.id).then()
        return prev.filter(s => s !== sym)
      }
      // Paywall: limit watchlist size for free users
      if (PAYWALL_ENABLED && prev.length >= PLANS.free.watchlistLimit) {
        alert(`Free plan allows up to ${PLANS.free.watchlistLimit} watchlist stocks. Upgrade to Pro for unlimited.`)
        return prev
      }
      supabase.from('watchlist').upsert({ symbol: sym, user_id: user.id }).then()
      return [...prev, sym]
    })
  }, [])

  return { list, toggle, has: (s: string) => list.includes(s), loaded }
}

function AddSymbolModal({ open, onClose, onAdd }: { open: boolean; onClose: () => void; onAdd: (sym: string) => void }) {
  const [query, setQuery] = useState('')
  const [suggestions, setSuggestions] = useState<string[]>([])
  const debounce = useRef<any>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => { if (open) { setQuery(''); setSuggestions([]); setTimeout(() => inputRef.current?.focus(), 50) } }, [open])
  useEffect(() => {
    if (!open) return
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [open, onClose])

  const search = (q: string) => {
    setQuery(q)
    clearTimeout(debounce.current)
    if (q.length < 2) { setSuggestions([]); return }
    debounce.current = setTimeout(async () => {
      const { data } = await supabase.from('prices').select('symbol').ilike('symbol', `%${q}%`).limit(20)
      const upper = q.toUpperCase()
      const sorted = (data?.map(r => r.symbol) || []).sort((a: string, b: string) => {
        const aStarts = a.startsWith(upper) ? 0 : 1
        const bStarts = b.startsWith(upper) ? 0 : 1
        return aStarts - bStarts || a.localeCompare(b)
      })
      setSuggestions(sorted.slice(0, 12))
    }, 200)
  }

  if (!open) return null
  return (
    <div className="fixed inset-0 z-[100] flex items-start justify-center pt-[15vh]" onClick={onClose}>
      <div className="absolute inset-0 bg-black/50 backdrop-blur-sm" />
      <div className="relative bg-[var(--surface)] border border-[var(--border)] rounded-2xl shadow-2xl w-[90vw] max-w-md overflow-hidden" onClick={e => e.stopPropagation()}>
        <div className="flex items-center gap-3 px-4 py-3 border-b border-[var(--border)]">
          <svg className="w-4 h-4 text-[var(--text-muted)]" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>
          <input ref={inputRef} value={query} onChange={e => search(e.target.value)} placeholder="Search symbol..."
            className="flex-1 bg-transparent text-title placeholder-[var(--text-muted)] focus:outline-none" />
          <button onClick={onClose} className="text-[var(--text-muted)] hover:text-[var(--text)] text-body">ESC</button>
        </div>
        <div className="max-h-[40vh] overflow-y-auto">
          {suggestions.length === 0 && query.length >= 2 && <div className="px-4 py-6 text-center text-title text-[var(--text-muted)]">No results</div>}
          {suggestions.length === 0 && query.length < 2 && <div className="px-4 py-6 text-center text-title text-[var(--text-muted)]">Type to search stocks...</div>}
          {suggestions.map(sym => (
            <button key={sym} onClick={() => { onAdd(sym); onClose() }}
              className="w-full text-left px-4 py-2.5 text-title hover:bg-[var(--surface-light)] transition flex items-center gap-3">
              <span className="font-medium">{sym}</span>
              <span className="text-label text-[var(--text-muted)] ml-auto">+ Add to watchlist</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

export default function Page() {
  return <Suspense fallback={null}><Dashboard /></Suspense>
}

class ChartErrorBoundary extends Component<{children: ReactNode; symbol: string}, {error: boolean}> {
  state = { error: false }
  static getDerivedStateFromError() { return { error: true } }
  componentDidUpdate(prev: {symbol: string}) { if (prev.symbol !== this.props.symbol) this.setState({ error: false }) }
  render() {
    if (this.state.error) return <div className="flex-1 flex items-center justify-center text-gray-500">Chart failed to load. Select another stock.</div>
    return this.props.children
  }
}

function Dashboard() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const [stocks, setStocks] = useState<StockRow[]>([])
  const [selected, setSelected] = useState<string | null>(() => searchParams.get('symbol'))
  const [signals, setSignals] = useState<SignalDetail[]>([])
  const [activeSignals, setActiveSignals] = useState<Set<number>>(new Set())
  const [confTip, setConfTip] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [filter, setFilter] = useState<'WATCHLIST' | 'ALL' | 'INDICES'>('WATCHLIST')

  // Sync tab from URL param on mount
  useEffect(() => {
    const tab = searchParams.get('tab')
    if (tab === 'ALL' || tab === 'INDICES') setFilter(tab)
  }, [])
  const [patternFilter, setPatternFilter] = useState<string>('all')
  const [sortBy, setSortBy] = useState<'status' | 'score' | 'change_pct' | 'symbol'>('status')
  const [panelOpen, setPanelOpen] = useState(true)
  const [addModalOpen, setAddModalOpen] = useState(false)
  const [sidebarW, setSidebarW] = useState(288) // 18rem = 288px
  const dragging = useRef(false)
  const watchlist = useWatchlist()
  const { prefs } = usePrefs()
  const minMcapRaw = prefs.minMcap * 10_000_000  // crores to raw rupees

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!dragging.current) return
      setSidebarW(Math.min(Math.max(window.innerWidth - e.clientX, 200), 500))
    }
    const onUp = () => { dragging.current = false; document.body.style.cursor = '' }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
    return () => { window.removeEventListener('mousemove', onMove); window.removeEventListener('mouseup', onUp) }
  }, [])

  // CDN data cache — loaded once, used for all stock lookups
  const cdnPrices = useRef<Map<string, any>>(new Map())
  const cdnSignals = useRef<Map<string, any[]>>(new Map())
  const cdnFundamentals = useRef<Map<string, any>>(new Map())
  const cdnResults = useRef<Map<string, { meeting_date: string; days: number }>>(new Map())
  const cdnPatternStats = useRef<Record<string, { win_rate: number; total: number }>>({})
  const cdnLoaded = useRef(false)
  const cdnLoading = useRef<Promise<void> | null>(null)

  const loadCDNData = async () => {
    if (cdnLoaded.current) return
    if (cdnLoading.current) return cdnLoading.current
    cdnLoading.current = (async () => {
      try {
        const [prices, signals, funds, results, trackRecord] = await Promise.all([
          fetchCDN<any[]>('api/prices.json'),
          fetchCDN<any[]>('api/signals.json'),
          fetchCDN<any[]>('api/fundamentals.json'),
          fetchCDN<any[]>('api/results.json').catch(() => []),
          fetchCDN<any>('api/track_record.json').catch(() => null),
        ])
        for (const p of prices) cdnPrices.current.set(p.symbol, p)
        for (const s of signals) {
          const arr = cdnSignals.current.get(s.symbol) || []
          arr.push(s)
          cdnSignals.current.set(s.symbol, arr)
        }
        for (const f of funds) cdnFundamentals.current.set(f.symbol, f)
        if (trackRecord?.by_pattern) cdnPatternStats.current = trackRecord.by_pattern
        const now = new Date(); now.setHours(0,0,0,0)
        for (const r of results) {
          try {
            const d = new Date(r.meeting_date)
            const days = Math.round((d.getTime() - now.getTime()) / 86400000)
            if (days >= 0 && days <= 7) cdnResults.current.set(r.symbol, { meeting_date: r.meeting_date, days })
          } catch {}
        }
        cdnLoaded.current = true
      } catch {}
    })()
    return cdnLoading.current
  }

  useEffect(() => { loadCDNData() }, [])

  useEffect(() => { fetchStocks() }, [])

  // Live prices from Yahoo Finance during market hours
  useEffect(() => {
    if (!watchlist.loaded || !watchlist.list.length) return
    const fetchLivePrices = async () => {
      const now = new Date()
      const h = now.getHours(), m = now.getMinutes()
      const mins = h * 60 + m
      const day = now.getDay()
      if (day === 0 || day === 6 || mins < 555 || mins > 990) return

      try {
        const syms = watchlist.list.map(s => s + '.NS').join(',')
        const res = await fetch(`/api/quotes?symbols=${syms}`)
        if (!res.ok) return
        const quotes: { symbol: string; price: number; change_pct: number | null }[] = await res.json()
        if (!quotes.length) return

        setStocks(prev => prev.map(s => {
          const q = quotes.find(q => q.symbol === s.symbol)
          if (!q || !q.price) return s
          return { ...s, price: q.price, change_pct: q.change_pct ?? s.change_pct }
        }))
      } catch {}
    }

    fetchLivePrices()
    const interval = setInterval(fetchLivePrices, 5 * 60 * 1000) // every 5 min
    return () => clearInterval(interval)
  }, [watchlist.loaded, watchlist.list])

  useEffect(() => {
    if (selected) { setActiveSignals(new Set()); fetchSignals(selected) }
  }, [selected])

  const getSignalSymbols = async () => {
    await loadCDNData()
    const since = new Date(Date.now() - 30 * 86400000).toISOString().slice(0, 10)

    if (cdnLoaded.current) {
      const symbols = new Map<string, string>()
      cdnSignals.current.forEach((sigs, sym) => {
        const recent = sigs.find(s => s.detected_on >= since)
        if (recent) symbols.set(sym, recent.signal_type)
      })
      return symbols
    }

    // Fallback to Supabase
    const symbols = new Map<string, string>()
    let from = 0
    const PAGE = 1000
    while (true) {
      const { data } = await supabase.from('signals')
        .select('symbol, signal_type')
        .gte('detected_on', since)
        .order('symbol')
        .range(from, from + PAGE - 1)
      if (!data?.length) break
      for (const r of data) if (!symbols.has(r.symbol)) symbols.set(r.symbol, r.signal_type)
      if (data.length < PAGE) break
      from += PAGE
    }
    return symbols
  }

  const fetchStocks = async () => {
    try {
      const { data: wl } = await supabase.from('watchlist').select('symbol')
      const wlSymbols = wl?.map(r => r.symbol) || []
      if (wlSymbols.length) {
        const allRows: StockRow[] = []
        for (let i = 0; i < wlSymbols.length; i += 50) {
          const rows = await fetchStockRows(wlSymbols.slice(i, i + 50))
          allRows.push(...rows)
        }
        setStocks(allRows)
        // Default to first watchlist stock (by watchlist order), not arbitrary DB order
        if (!selected && wlSymbols.length) {
          const firstWl = allRows.find(r => wlSymbols[0] === r.symbol) || allRows[0]
          if (firstWl) selectSymbol(firstWl.symbol)
        }
      }
      // If no watchlist stocks, default to ALL tab and load signal stocks
      if (!wlSymbols?.length) {
        setFilter('ALL')
      }
    } catch (e) { console.error(e) }
    finally { setLoading(false) }
  }

  // Load signal stocks eagerly (not just on tab switch)
  useEffect(() => {
    if (!loading && !signalStocksLoaded && !signalLoading) {
      loadSignalStocks()
    }
  }, [loading])

  const selectSymbol = useCallback((sym: string | null) => {
    setSelected(sym)
    if (sym) router.replace(`/scan?symbol=${sym}`, { scroll: false })
    else router.replace('/scan', { scroll: false })
  }, [router])
  const [signalStocksLoaded, setSignalStocksLoaded] = useState(false)
  const [signalLoading, setSignalLoading] = useState(false)
  const [indices, setIndices] = useState<StockRow[]>([])
  const [indicesLoaded, setIndicesLoaded] = useState(false)

  const TRACKED_INDICES = [
    'Nifty 50', 'Nifty Bank', 'Nifty IT', 'Nifty Pharma', 'Nifty Auto',
    'Nifty Metal', 'Nifty FMCG', 'Nifty Energy', 'Nifty Realty',
    'Nifty Infrastructure', 'Nifty Financial Services', 'Nifty Next 50',
    'Nifty 500', 'NIFTY Midcap 100', 'NIFTY Smallcap 100', 'India VIX',
  ]

  useEffect(() => {
    if (filter === 'INDICES' && !indicesLoaded) {
      loadIndices()
    }
  }, [filter])

  const loadIndices = async () => {
    try {
      const { data } = await supabase.from('prices')
        .select('symbol, close, prev_close')
        .in('symbol', TRACKED_INDICES)
      const rows: StockRow[] = (data || []).map(p => {
        const change = p.prev_close ? ((p.close - p.prev_close) / p.prev_close) * 100 : null
        return {
          symbol: p.symbol,
          score: null, signal: null, insight_code: null,
          price: p.close,
          change_pct: change ? Math.round(change * 100) / 100 : null,
          status: null, surfer_status: null, is_surfer: false,
          urgency: 0, market_cap: null, pe_ratio: null, fundamental_score: null,
        }
      })
      setIndices(rows)
      setIndicesLoaded(true)
    } catch (e) { console.error(e) }
  }

  // Signal stocks loaded eagerly above

  const loadSignalStocks = async () => {
    setSignalLoading(true)
    try {
      const signalMap = await getSignalSymbols()
      const newSyms = Array.from(signalMap.keys()).filter(s => !stocks.find(st => st.symbol === s))
      console.log(`loadSignalStocks: ${signalMap.size} signal symbols, ${newSyms.length} new (not in current ${stocks.length} stocks)`)
      if (newSyms.length) {
        const allRows: StockRow[] = []
        for (let i = 0; i < newSyms.length; i += 50) {
          const rows = await fetchStockRows(newSyms.slice(i, i + 50))
          for (const row of rows) {
            if (!row.signal) row.signal = signalMap.get(row.symbol) ?? null
          }
          allRows.push(...rows.filter(r => r.signal))
        }
        setStocks(prev => [...prev, ...allRows])
      }
      setSignalStocksLoaded(true)
    } catch (e) { console.error(e) }
    finally { setSignalLoading(false) }
  }

  const fetchStockRows = async (symbols: string[]): Promise<StockRow[]> => {
    if (!symbols.length) return []

    await loadCDNData()

    let priceData: any[], signalData: any[], fundData: any[]

    if (cdnLoaded.current) {
      // Use CDN data — filter in memory
      priceData = symbols.map(s => cdnPrices.current.get(s)).filter(Boolean)
      signalData = symbols.flatMap(s => cdnSignals.current.get(s) || [])
      fundData = symbols.map(s => cdnFundamentals.current.get(s)).filter(Boolean)
    } else {
      // Fallback to Supabase
      const [p, s, f] = await Promise.all([
        supabase.from('prices').select('symbol, close, prev_close').in('symbol', symbols),
        supabase.from('signals').select('symbol, signal_type, pattern, confidence, drawing, buy_price').in('symbol', symbols).order('confidence', { ascending: false }).limit(symbols.length * 3),
        supabase.from('fundamentals').select('symbol, market_cap, pe_ratio, fundamental_score').in('symbol', symbols),
      ])
      priceData = p.data || []
      signalData = s.data || []
      fundData = f.data || []
    }

    const priceMap = new Map<string, any>()
    for (const p of priceData) priceMap.set(p.symbol, p)

    const patternMap = new Map<string, any>()
    const surferMap = new Map<string, any>()
    for (const s of signalData) {
      if (s.pattern?.startsWith('Surfer')) {
        if (!surferMap.has(s.symbol)) surferMap.set(s.symbol, s)
      } else {
        if (!patternMap.has(s.symbol)) patternMap.set(s.symbol, s)
      }
    }

    const fundMap = new Map<string, any>()
    for (const f of fundData) fundMap.set(f.symbol, f)

    // Build rows for ALL requested symbols (not just those with signals)
    const allSymbols = new Set([...symbols, ...Array.from(patternMap.keys()), ...Array.from(surferMap.keys())])
    
    // Map backend statuses to unified action-based statuses
    const mapToActionStatus = (patStatus: string | null, surfStatus: string | null, signalType: string | null): string | null => {
      if (patStatus === 'BREAKDOWN') return 'BREAKDOWN'
      if (patStatus === 'BREAKOUT' || patStatus === '52W_BREAKOUT') return 'BREAKOUT'
      if (surfStatus === 'ENTRY') return 'RETEST'
      if (surfStatus === 'EXIT') return 'BREAKDOWN'
      if (patStatus === 'NEAR_BREAKOUT' || patStatus === 'NEAR_BREAKDOWN' || surfStatus === 'NEAR_EMA') return 'WATCH'
      if (surfStatus === 'SURFING' || patStatus === 'FORMING') return null
      return null
    }
    
    const rows: StockRow[] = []
    allSymbols.forEach(sym => {
      const pat: any = patternMap.get(sym)
      const surf: any = surferMap.get(sym)
      const primary = pat || surf
      const patStatus = pat?.drawing?.status ?? null
      const surfStatus = surf?.drawing?.status ?? null
      const signalType = primary?.signal_type ?? null
      const actionStatus = mapToActionStatus(patStatus, surfStatus, signalType)
      
      const URGENCY: Record<string, number> = { 'BREAKOUT': 5, 'RETEST': 5, 'BREAKDOWN': 4, 'WATCH': 3 }
      const urgency = URGENCY[actionStatus || ''] || 0
      const confluence = (pat && surf) ? 2 : 0
      
      const fund = fundMap.get(sym)
      const px = priceMap.get(sym)
      const change = px && px.prev_close ? ((px.close - px.prev_close) / px.prev_close) * 100 : null
      rows.push({
        symbol: sym,
        score: primary?.confidence ?? null,
        signal: primary?.signal_type ?? null,
        insight_code: primary?.pattern ?? null,
        price: px?.close ?? null,
        change_pct: change ? Math.round(change * 100) / 100 : null,
        status: actionStatus,
        surfer_status: surfStatus,
        is_surfer: !!surf,
        urgency: urgency + confluence,
        market_cap: fund?.market_cap ?? null,
        pe_ratio: fund?.pe_ratio ?? null,
        fundamental_score: fund?.fundamental_score ?? null,
      })
    })
    return rows
  }

  const [selectedFund, setSelectedFund] = useState<any>(null)

  const fetchSignals = async (sym: string) => {
    const { data } = await supabase.from('signals')
      .select('*').eq('symbol', sym).order('detected_on', { ascending: false }).order('confidence', { ascending: false }).limit(20)
    // Keep only the latest detection per pattern name
    const seen = new Map<string, any>()
    for (const s of data || []) {
      if (!seen.has(s.pattern)) seen.set(s.pattern, s)
    }
    setSignals(Array.from(seen.values()).sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0)))
    // Fetch full fundamentals for selected stock
    const { data: fund } = await supabase.from('fundamentals')
      .select('*').eq('symbol', sym).limit(1)
    setSelectedFund(fund?.[0] || null)
  }

  const ETF_RE = /(?:ETF|BEES|IETF|BETF|LIQUID|GOLDETF|SILVETF|SILVRETF|BBETF)$/i
  const ETF_EXACT = new Set(['AONEGOLD','AXISGOLD','BBNPPGOLD','CHOICEGOLD','EGOLD','ESILVER','GOLD1','GOLD360','SILVER','SILVER1','SILVER360','TATAGOLD','TATSILV','UNIONGOLD','IVZINGOLD','LICMFGOLD','MOGOLD','MOSILVER','GROWWGOLD','GROWWSLVR','SBIETFPB','SBILIQETF','SBISILVER','ELIQUID'])
  const isEtf = (s: string) => ETF_RE.test(s) || ETF_EXACT.has(s)

  // Filter + sort
  // Unique patterns from loaded signals for filter chips
  const availablePatterns = Array.from(new Set(
    Array.from(cdnSignals.current.values()).flat()
      .map(s => (s.pattern || '').replace(' (W)', ''))
      .filter(Boolean)
  )).sort()

  const filtered = (filter === 'INDICES' ? indices : stocks)
    .filter(s => {
      if (filter === 'INDICES') return true
      if (isEtf(s.symbol)) return false
      if (filter === 'WATCHLIST') return watchlist.has(s.symbol)
      const mcapOk = minMcapRaw === 0 || (s.market_cap != null && s.market_cap >= minMcapRaw)
      const peOk = s.pe_ratio === null || s.pe_ratio > 0
      if (s.signal === null) return false
      // Pattern filter
      if (patternFilter !== 'all') {
        const sigs = cdnSignals.current.get(s.symbol) || []
        const hasPattern = sigs.some(sig => (sig.pattern || '').replace(' (W)', '') === patternFilter)
        if (!hasPattern) return false
      }
      return mcapOk && peOk
    })

  const STATUS_RANK: Record<string, number> = { 'BREAKOUT': 6, 'RETEST': 5, 'BREAKDOWN': 4, 'WATCH': 3 }

  const getSection = (s: StockRow) => {
    if (s.status === 'BREAKOUT') return 'BREAKOUT'
    if (s.status === 'RETEST') return 'RETEST'
    if (s.status === 'BREAKDOWN') return 'BREAKDOWN'
    if (s.status === 'WATCH') return 'WATCH'
    return 'OTHER'
  }

  const sortFn = (a: StockRow, b: StockRow) => {
    if (sortBy === 'symbol') return a.symbol.localeCompare(b.symbol)
    if (sortBy === 'change_pct') return (b.change_pct ?? -999) - (a.change_pct ?? -999)
    if (sortBy === 'score') return (b.score ?? -999) - (a.score ?? -999)
    // Default 'status': rank → score
    const ra = STATUS_RANK[a.status || ''] || 0
    const rb = STATUS_RANK[b.status || ''] || 0
    if (ra !== rb) return rb - ra
    return (b.score ?? -999) - (a.score ?? -999)
  }

  const sorted = filtered.sort(sortFn)

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!selected || !sorted.length) return
      if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return
      e.preventDefault()
      const idx = sorted.findIndex(s => s.symbol === selected)
      if (idx === -1) return
      const next = e.key === 'ArrowDown' ? Math.min(idx + 1, sorted.length - 1) : Math.max(idx - 1, 0)
      selectSymbol(sorted[next].symbol)
      // Scroll into view
      setTimeout(() => {
        document.querySelector(`[data-symbol="${sorted[next].symbol}"]`)?.scrollIntoView({ block: 'nearest' })
      }, 0)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [selected, sorted])

  const selectedStock = stocks.find(s => s.symbol === selected)

  if (loading) return <div className="flex items-center justify-center h-[80vh] text-gray-500">
    <div className="w-full max-w-md px-8 space-y-3">
      {Array.from({ length: 6 }).map((_, i) => (
        <div key={i} className="flex items-center gap-3 animate-pulse">
          <div className="w-16 h-4 bg-[var(--surface-light)] rounded" />
          <div className="flex-1" />
          <div className="w-12 h-4 bg-[var(--surface-light)] rounded" />
        </div>
      ))}
    </div>
  </div>

  return (
    <div className="flex h-[calc(100vh-48px)] md:h-[calc(100vh-48px)] overflow-hidden relative pb-[44px] md:pb-0">
      {/* Mobile bottom bar */}
      <div className="md:hidden fixed bottom-0 left-0 right-0 z-50 bg-[var(--bg)] border-t border-[var(--border)] flex">
        <button onClick={() => setPanelOpen(false)}
          className={`flex-1 py-2.5 text-label font-medium transition ${!panelOpen ? 'text-accent' : 'text-[var(--text-muted)]'}`}>
          📊 Chart
        </button>
        <button onClick={() => setPanelOpen(true)}
          className={`flex-1 py-2.5 text-label font-medium transition ${panelOpen ? 'text-accent' : 'text-[var(--text-muted)]'}`}>
          📋 Stocks
        </button>
      </div>

      {/* Stock list panel — order-2 puts it on the right on desktop */}
      <div
        style={{ width: sidebarW }}
        className={`${panelOpen ? 'translate-x-0' : 'translate-x-full'} md:translate-x-0 transition-transform duration-200 fixed md:static inset-y-[48px] right-0 z-40 w-[85vw] md:w-auto flex-shrink-0 border-l border-[var(--border)] flex flex-col bg-[var(--bg)] order-2`}
      >
        {/* Resize handle — now on left side */}
        <div
          onMouseDown={() => { dragging.current = true; document.body.style.cursor = 'col-resize' }}
          className="hidden md:block absolute top-0 left-0 w-1 h-full cursor-col-resize hover:bg-blue-500/40 active:bg-blue-500/60 z-50"
        />
        {/* Toolbar */}
        <div className="flex items-center gap-1.5 px-2 py-1.5 border-b border-[var(--border)]">
          {/* Filter — sliding indicator */}
          {(() => {
            const tabs = [['WATCHLIST', 'Watchlist'], ['ALL', 'Signals'], ['INDICES', 'Indices']] as const
            const idx = tabs.findIndex(([k]) => k === filter)
            return (
              <div className="relative flex bg-[var(--surface)] rounded-lg p-[3px] flex-1 min-w-0">
                {/* Sliding pill */}
                <div className="absolute top-[3px] bottom-[3px] rounded-md bg-[var(--bg)] shadow-sm transition-all duration-200 ease-out"
                  style={{ width: `calc(${100/tabs.length}% - 2px)`, left: `calc(${idx * 100/tabs.length}% + 1px)` }} />
                {tabs.map(([k, label]) => (
                  <button key={k} onClick={() => setFilter(k as any)}
                    className={`relative z-10 flex-1 text-label py-1 rounded-md font-medium transition-colors duration-150 ${
                      filter === k ? 'text-[var(--text)]' : 'text-[var(--text-muted)] hover:text-[var(--text)]'
                    }`}>{label}</button>
                ))}
              </div>
            )
          })()}
          {/* Sort button */}
          <div className="relative group">
            <button className="w-6 h-6 flex items-center justify-center rounded-md text-[var(--text-muted)] hover:text-[var(--text)] hover:bg-[var(--surface)] transition"
              title={`Sort: ${sortBy}`}>
              <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}><path d="M3 7h6M3 12h10M3 17h14"/></svg>
            </button>
            <div className="absolute right-0 top-full mt-1 bg-[var(--surface)] border border-[var(--border)] rounded-lg shadow-xl z-50 py-1 min-w-[100px] opacity-0 invisible group-hover:opacity-100 group-hover:visible transition-all">
              {([['status', 'Status'], ['score', 'Score'], ['change_pct', 'Change'], ['symbol', 'A–Z']] as const).map(([k, label]) => (
                <button key={k} onClick={() => setSortBy(prev => prev === k ? 'status' : k as any)}
                  className={`w-full text-left px-3 py-1.5 text-body transition ${
                    sortBy === k ? 'text-accent font-medium' : 'text-[var(--text-muted)] hover:text-[var(--text)] hover:bg-[var(--surface-light)]'
                  }`}>{label}{sortBy === k ? ' ✓' : ''}</button>
              ))}
            </div>
          </div>
          {/* Add symbol */}
          <button onClick={() => setAddModalOpen(true)}
            className="w-6 h-6 flex items-center justify-center rounded-md text-[var(--text-muted)] hover:text-accent hover:bg-accent/10 transition flex-shrink-0"
            title="Add symbol">
            <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}><path d="M12 5v14M5 12h14"/></svg>
          </button>
        </div>
        {/* Pattern filter chips — only shown in Signals tab */}
        {filter === 'ALL' && availablePatterns.length > 0 && (
          <div className="flex items-center gap-1 px-2 py-1 border-b border-[var(--border)] overflow-x-auto scrollbar-hide">
            <button onClick={() => setPatternFilter('all')}
              className={`flex-shrink-0 px-2 py-0.5 rounded-full text-label font-medium transition ${
                patternFilter === 'all' ? 'bg-accent/20 text-accent' : 'text-[var(--text-muted)] hover:text-[var(--text)]'
              }`}>All</button>
            {availablePatterns.map(p => (
              <button key={p} onClick={() => setPatternFilter(patternFilter === p ? 'all' : p)}
                className={`flex-shrink-0 px-2 py-0.5 rounded-full text-label font-medium transition whitespace-nowrap ${
                  patternFilter === p ? 'bg-accent/20 text-accent' : 'text-[var(--text-muted)] hover:text-[var(--text)]'
                }`}>{p}</button>
            ))}
          </div>
        )}
        <AddSymbolModal open={addModalOpen} onClose={() => setAddModalOpen(false)} onAdd={async (sym) => {
          await watchlist.toggle(sym)
          if (!stocks.find(s => s.symbol === sym)) {
            const rows = await fetchStockRows([sym])
            if (rows.length) setStocks(prev => [...prev, ...rows])
          }
          selectSymbol(sym)
        }} />

        {/* Stock list */}
        <div className="flex-1 overflow-y-auto">
          {(() => {
            const showSections = filter === 'ALL' && sortBy === 'status'
            let lastSection = ''
            return sorted.map(s => {
              const section = showSections ? getSection(s) : ''
              const showHeader = showSections && section && section !== lastSection
              if (showHeader) lastSection = section
              const count = showHeader ? sorted.filter(x => getSection(x) === section).length : 0
              return (
                <FadeIn key={s.symbol} delay={Math.min(sorted.indexOf(s) * 20, 200)}>
                  {showHeader && (
                    <div className="sticky top-0 z-10 px-3 py-1.5 text-label font-semibold uppercase tracking-wide text-[var(--text-muted)] bg-[var(--bg)]/95 backdrop-blur-sm border-b border-[var(--border)]">
                      {section} <span className="opacity-50">({count})</span>
                    </div>
                  )}
                  <StockListItem stock={s} selected={selected === s.symbol}
                    onSelect={(sym) => { selectSymbol(sym); setPanelOpen(false) }} watched={watchlist.has(s.symbol)} onToggleWatch={watchlist.toggle}
                    resultDays={cdnResults.current.get(s.symbol)?.days} />
                </FadeIn>
              )
            })
          })()}
          {sorted.length === 0 && (
            <div className="text-center py-8 text-gray-400 dark:text-gray-600 text-title">
              {filter === 'WATCHLIST' ? 'No stocks in watchlist — star some stocks first' : 'No stocks match filters'}
            </div>
          )}
        </div>

        {/* Bottom info bar */}
        {selectedStock && (
          <div className="border-t border-[var(--border)] bg-[var(--surface)]">
            <div className="flex items-center gap-2 px-3 py-2">
              <button onClick={() => watchlist.toggle(selected!)} className="text-yellow-500/40 hover:text-yellow-500 transition flex-shrink-0">
                {watchlist.has(selected!) ? <StarIcon className="w-3.5 h-3.5 text-yellow-500" /> : <StarOutline className="w-3.5 h-3.5" />}
              </button>
              <span className="font-semibold text-body">{selectedStock.symbol}</span>
              {selectedStock.price && <AnimatedNumber value={selectedStock.price} className="font-mono text-body"
                format={n => `₹${n.toLocaleString('en-IN', { minimumFractionDigits: 1 })}`} />}
              {selectedStock.change_pct !== null && (
                <AnimatedNumber value={selectedStock.change_pct}
                  className={`font-mono text-body ${selectedStock.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}
                  format={n => `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`} />
              )}
              {selectedStock.signal && (
                <span className={`ml-auto px-1.5 py-0.5 rounded text-label font-bold ${
                  selectedStock.signal === 'BUY' ? SIGNAL_COLORS.bullStrong : SIGNAL_COLORS.bearStrong
                }`}>{selectedStock.signal === 'BUY' ? 'Bullish' : 'Bearish'}</span>
              )}
              {(() => {
                const rd = cdnResults.current.get(selectedStock.symbol)
                return rd ? <Link href="/results" className="px-1.5 py-0.5 rounded text-label font-bold bg-yellow-400/15 text-yellow-400 hover:bg-yellow-400/25 transition">
                  Results {rd.days === 0 ? 'today' : rd.days === 1 ? 'tomorrow' : `in ${rd.days}d`}
                </Link> : null
              })()}
            </div>
            <details className="group" open>
              <summary className="flex items-center gap-2 px-3 py-1 cursor-pointer text-label text-[var(--text-muted)] hover:text-[var(--text)] border-t border-[var(--border)]/50">
                <span>Details</span>
                {selectedStock.status && <span className={`text-label font-bold ${
                  selectedStock.status === 'BREAKOUT' || selectedStock.status === 'RETEST' ? 'text-bull' :
                  selectedStock.status === 'WATCH' ? 'text-[var(--text-muted)]' :
                  selectedStock.status === 'BREAKDOWN' ? 'text-bear' :
                  'text-[var(--text-muted)]'
                }`}>{selectedStock.status}</span>}
                {selectedStock.surfer_status && <span className={`text-label font-bold ${
                  selectedStock.surfer_status === 'ENTRY' ? 'text-bull' :
                  selectedStock.surfer_status === 'EXIT' ? 'text-bear' :
                  selectedStock.surfer_status === 'NEAR_EMA' ? 'text-[var(--text-muted)]' :
                  selectedStock.surfer_status === 'SURFING' ? 'text-[var(--text-muted)]' : 'text-[var(--text-muted)]'
                }`}>{selectedStock.surfer_status === 'SURFING' ? 'Surfing' : selectedStock.surfer_status === 'ENTRY' ? 'EMA Retest' : selectedStock.surfer_status === 'EXIT' ? 'EMA Break' : selectedStock.surfer_status === 'NEAR_EMA' ? 'Near EMA' : selectedStock.surfer_status}</span>}
                <span className="ml-auto group-open:rotate-180 transition">▾</span>
              </summary>
              <div className="grid grid-cols-3 gap-x-3 gap-y-1.5 px-3 py-2 text-body">
                {selectedStock.market_cap != null && <div><span className="text-[var(--text-muted)]">MCap</span><br/><span className="font-mono">₹{(selectedStock.market_cap / 10000000).toFixed(0)} Cr</span></div>}
                {selectedStock.pe_ratio != null && <div><span className="text-[var(--text-muted)]">PE</span><br/><span className="font-mono">{selectedStock.pe_ratio}</span></div>}
                {selectedStock.fundamental_score != null && <div><span className="text-[var(--text-muted)]">F-Score</span><br/><span className={`font-mono font-bold ${selectedStock.fundamental_score >= 4 ? 'text-bull' : selectedStock.fundamental_score >= 2 ? 'text-[var(--text)]' : ''}`}>{selectedStock.fundamental_score}</span></div>}
                {selectedStock.score != null && <div><span className="text-[var(--text-muted)]">Confidence</span><br/><span className="font-mono">{(selectedStock.score * 100).toFixed(0)}%</span></div>}
                {selectedStock.status && <div><span className="text-[var(--text-muted)]">Pattern</span><br/><span>{selectedStock.status.replace(/_/g, ' ')}</span></div>}
                {selectedStock.surfer_status && <div><span className="text-[var(--text-muted)]">Surfer</span><br/><span>{selectedStock.surfer_status.replace(/_/g, ' ')}</span></div>}
              </div>
            </details>
          </div>
        )}
      </div>

      {/* Chart + details panel — order-1 puts it on the left */}
      <div className="flex-1 flex flex-col overflow-hidden order-1">
        {selected ? (
          <>
            {/* Chart */}
            <div className="flex-1 min-h-0 p-2" style={{ minHeight: '400px' }}>
              <ChartErrorBoundary symbol={selected}>
              {(() => {
                const firstActive = activeSignals.size > 0 ? Math.min(...Array.from(activeSignals)) : null
                const sig = firstActive != null ? signals[firstActive] : null
                return <StockChart symbol={selected} activeSignalPattern={sig?.pattern} overlayLines={sig ? [
                  ...(sig.target_price ? [{ price: sig.target_price!, color: '#22c55e', label: 'Target' }] : []),
                  ...(sig.stop_loss ? [{ price: sig.stop_loss!, color: '#ef4444', label: 'SL' }] : []),
                  ...(sig.buy_price ? [{ price: sig.buy_price!, color: '#3b82f6', label: 'Entry' }] : []),
                ] : undefined} />
              })()}
              </ChartErrorBoundary>
            </div>

            {/* Signal details + fundamentals */}
            {(signals.length > 0 || selectedFund) && (
              <div className="border-t border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-900/50 max-h-[40vh] overflow-y-auto">
                <div className="flex flex-col divide-y divide-gray-200 dark:divide-gray-800">
                  {signals.map((sig, i) => (
                    <div key={i}>
                      <div onClick={() => setActiveSignals(prev => {
                        const next = new Set(prev)
                        next.has(i) ? next.delete(i) : next.add(i)
                        return next
                      })}
                        className="flex items-center gap-3 px-4 py-2 cursor-pointer hover:bg-[var(--surface-light)]/50 text-title">
                        <span className={`px-1.5 py-0.5 rounded text-label font-bold ${
                          sig.signal_type === 'BUY' ? SIGNAL_COLORS.bull : SIGNAL_COLORS.bear
                        }`}>{sig.signal_type === 'BUY' ? 'Bullish' : 'Bearish'}</span>
                        <span className="text-body text-[var(--text-muted)]">{sig.pattern}</span>
                        {(() => {
                          const norm = sig.pattern.endsWith(' (W)') ? sig.pattern.slice(0, -4) : sig.pattern
                          const ps = cdnPatternStats.current[norm]
                          return ps && ps.total >= 10 && ps.win_rate >= 30 ? (
                            <span className="text-label font-mono text-bull/70">{ps.win_rate}%</span>
                          ) : null
                        })()}
                        {sig.drawing?.status && (
                          <span className={`px-1.5 py-0.5 rounded text-label font-bold ${
                            sig.drawing.status === 'BREAKOUT' ? 'bg-bull/20 text-bull' :
                            sig.drawing.status === 'NEAR_BREAKOUT' ? 'bg-yellow-500/20 text-yellow-400' :
                            'bg-gray-700 text-gray-400'
                          }`}>{sig.drawing.status.replace(/_/g, ' ')}</span>
                        )}
                        {sig.confirmations?.stage2_weeks > 0 && (() => {
                          const w = sig.confirmations.stage2_weeks
                          const color = w <= 4 ? 'bg-bull/20 text-bull' : w <= 16 ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'
                          return <span className={`px-1.5 py-0.5 rounded text-label font-bold ${color}`}>S2 · {w}w</span>
                        })()}
                        {sig.risk_reward && (
                          <span className="text-[var(--text-muted)] text-body ml-auto"
                            title={`Risk:Reward — for every ₹1 risked, potential gain is ₹${sig.risk_reward.toFixed(1)}`}>
                            R:R {sig.risk_reward.toFixed(1)}
                          </span>
                        )}
                        {(() => {
                          const ml = (sig as any).ml_score
                          const c = ml ?? sig.confidence
                          if (c == null) return null
                          // For SELL signals, low ML score = bearish confirmation (invert grade)
                          const score = sig.signal_type === 'SELL' ? 1 - c : c
                          const { label, color } = signalGrade(score)
                          const title = ml != null ? `ML score: ${(ml*100).toFixed(0)}%` : `Confidence: ${(c*100).toFixed(0)}%`
                          return <span className={`text-body font-bold ${color}`} title={title}>{label}</span>
                        })()}
                        <span className={`text-[var(--text-muted)] text-body transition ${activeSignals.has(i) ? 'rotate-180' : ''}`}>▼</span>
                      </div>
                      {activeSignals.has(i) && (
                        <div className="px-4 py-2 bg-[var(--surface-light)]/50 grid grid-cols-2 sm:grid-cols-4 gap-3 text-body">
                          {sig.buy_price && <div><span className="text-[var(--text-muted)]">Price</span><br/><span className="font-mono">₹{sig.buy_price}</span></div>}
                          {sig.target_price && <div><span className="text-[var(--text-muted)]">{sig.signal_type === 'BUY' ? 'Upside' : 'Downside'}</span><br/><span className={`font-mono ${sig.signal_type === 'BUY' ? 'text-bull' : 'text-bear'}`}>₹{sig.target_price}</span></div>}
                          {sig.stop_loss && <div><span className="text-[var(--text-muted)]">Risk</span><br/><span className={`font-mono ${sig.signal_type === 'BUY' ? 'text-bear' : 'text-bull'}`}>₹{sig.stop_loss}</span></div>}
                          {sig.drawing?.distance_pct != null && <div><span className="text-[var(--text-muted)]">From Line</span><br/><span className="font-mono">{sig.drawing.distance_pct > 0 ? '+' : ''}{sig.drawing.distance_pct}%</span></div>}
                          {(() => {
                            const ml = (sig as any).ml_score
                            const c = ml ?? sig.confidence
                            if (c == null) return null
                            const label = ml != null ? 'ML Score' : 'Score'
                            const tip = ml != null
                              ? `Probability this stock hits +8% before -3% in 30 days, based on 5 years of NSE data. ≥80% = high confidence.`
                              : `Signal confidence based on volume, trend, and pattern quality.`
                            return (
                              <div title={tip}>
                                <span className="text-[var(--text-muted)]">{label}</span><br/>
                                <span className="font-mono">{(c * 100).toFixed(0)}%</span>
                                {!ml && confidenceSummary(sig.confirmations, sig.signal_type) && (
                                  <button onClick={e => { e.stopPropagation(); setConfTip(confTip === i ? null : i) }}
                                    className="ml-1 text-[var(--text-muted)] hover:text-[var(--text)] text-label">ⓘ</button>
                                )}
                              </div>
                            )
                          })()}
                          <div><span className="text-[var(--text-muted)]">Detected</span><br/><span>{(() => {
                            const d = new Date(sig.detected_on); const now = new Date(); now.setHours(0,0,0,0)
                            const days = Math.round((now.getTime() - d.getTime()) / 86400000)
                            return days === 0 ? 'Today' : days === 1 ? 'Yesterday' : `${days}d ago`
                          })()}</span></div>
                          {sig.confirmations?.stage2_weeks > 0 && (
                            <div title="Stock is above all major moving averages in a confirmed uptrend (Minervini Stage 2)">
                              <span className="text-[var(--text-muted)]">Stage 2</span><br/>
                              <span className="font-mono">{sig.confirmations.stage2_weeks}w{sig.confirmations.stage2_since ? ` (since ${sig.confirmations.stage2_since})` : ''}</span>
                            </div>
                          )}
                          {sig.confirmations?.tight_stars > 0 && (
                            <div title={`Held intraday lows for ${sig.confirmations.tight_days} of last 60 days — sign of institutional accumulation`}>
                              <span className="text-[var(--text-muted)]">Tightness</span><br/>
                              <span className="font-mono text-bull">
                                {'★'.repeat(sig.confirmations.tight_stars)}{'☆'.repeat(3 - sig.confirmations.tight_stars)}
                                <span className="text-[var(--text-muted)] ml-1 text-label">{sig.confirmations.tight_days}d</span>
                              </span>
                            </div>
                          )}
                          {confTip === i && confidenceSummary(sig.confirmations, sig.signal_type) && <div className="col-span-2 sm:col-span-4 text-label text-[var(--text-muted)] bg-[var(--surface-light)] rounded px-2 py-1">{confidenceSummary(sig.confirmations, sig.signal_type)}</div>}
                        </div>
                      )}
                    </div>
                  ))}
                  {/* Fundamentals — always shown if data exists */}
                  {selectedFund && (
                    <details className="group">
                      <summary className="flex items-center gap-3 px-4 py-2 cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-800/50 text-title">
                        <span className={`px-1.5 py-0.5 rounded text-body font-bold ${
                          (selectedFund?.fundamental_score ?? 0) >= 4 ? 'bg-bull/20 text-bull' :
                          (selectedFund?.fundamental_score ?? 0) >= 2 ? 'bg-yellow-500/20 text-yellow-400' :
                          'bg-gray-700 text-gray-400'
                        }`}>F{selectedFund?.fundamental_score ?? '?'}</span>
                        <span className="text-gray-300 font-medium">Fundamentals</span>
                        {selectedFund?.pe_ratio && <span className="text-gray-500 text-body ml-auto">PE {selectedFund.pe_ratio}</span>}
                        <span className="text-gray-600 text-body group-open:rotate-180 transition">▼</span>
                      </summary>
                      <div className="px-4 py-2 bg-gray-50 dark:bg-gray-800/30 grid grid-cols-2 sm:grid-cols-4 gap-3 text-body">
                        {selectedFund?.market_cap && <div><span className="text-gray-500">Market Cap</span><br/><span className="font-mono">₹{(selectedFund.market_cap / 10000000).toFixed(0)} Cr</span></div>}
                        {selectedFund?.pe_ratio && <div><span className="text-gray-500">PE Ratio</span><br/><span className="font-mono">{selectedFund.pe_ratio}</span></div>}
                        {selectedFund?.sales_growth_ttm != null && <div><span className="text-gray-500">Sales Growth (TTM)</span><br/><span className={`font-mono ${selectedFund.sales_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{selectedFund.sales_growth_ttm}%</span></div>}
                        {selectedFund?.profit_growth_ttm != null && <div><span className="text-gray-500">Profit Growth (TTM)</span><br/><span className={`font-mono ${selectedFund.profit_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{selectedFund.profit_growth_ttm}%</span></div>}
                        {selectedFund?.opm_latest != null && <div><span className="text-gray-500">OPM</span><br/><span className="font-mono">{selectedFund.opm_latest}% {selectedFund.opm_expanding ? '↑' : ''}</span></div>}
                        {selectedFund?.roe_latest != null && <div><span className="text-gray-500">RoE</span><br/><span className="font-mono">{selectedFund.roe_latest}% {selectedFund.roe_improving ? '↑' : ''}</span></div>}
                        {selectedFund?.sales_growth_3y != null && <div><span className="text-gray-500">Sales Growth (3Y)</span><br/><span className="font-mono">{selectedFund.sales_growth_3y}%</span></div>}
                        {selectedFund?.profit_growth_3y != null && <div><span className="text-gray-500">Profit Growth (3Y)</span><br/><span className="font-mono">{selectedFund.profit_growth_3y}%</span></div>}
                        {selectedFund?.eps && <div><span className="text-gray-500">EPS</span><br/><span className="font-mono">₹{selectedFund.eps}</span></div>}
                        {selectedFund?.sector && <div><span className="text-gray-500">Sector</span><br/><span>{selectedFund.sector}</span></div>}
                      </div>
                    </details>
                  )}
                </div>
              </div>
            )}
          </>
        ) : (
          <div className="flex-1 flex items-center justify-center text-gray-400 dark:text-gray-600">
            Select a stock from the list
          </div>
        )}
      </div>
    </div>
  )
}

function StockListItem({ stock, selected, onSelect, watched, onToggleWatch, resultDays }: {
  stock: StockRow; selected: boolean; onSelect: (s: string) => void
  watched: boolean; onToggleWatch: (s: string) => void
  resultDays?: number
}) {
  const prevPrice = useRef(stock.price)
  const [tick, setTick] = useState<string>('')

  useEffect(() => {
    if (prevPrice.current != null && stock.price != null && stock.price !== prevPrice.current) {
      setTick(stock.price > prevPrice.current ? 'tick-up' : 'tick-down')
      const t = setTimeout(() => setTick(''), 800)
      prevPrice.current = stock.price
      return () => clearTimeout(t)
    }
    prevPrice.current = stock.price
  }, [stock.price])

  const borderColor = STATUS_BORDER[stock.status || ''] || 'border-transparent'
  const statusColor = STATUS_COLORS[stock.status || ''] || 'text-[var(--text-muted)]'

  return (
    <div data-symbol={stock.symbol} onClick={() => onSelect(stock.symbol)}
      className={`flex items-center gap-2 px-3 py-2.5 md:py-2 cursor-pointer border-l-2 transition ${tick} ${
        selected ? `bg-[var(--surface-light)] ${borderColor}` : `${borderColor} hover:bg-[var(--surface-light)]/50`
      }`}>
      <button onClick={e => { e.stopPropagation(); onToggleWatch(stock.symbol) }}
        className="text-yellow-500/30 hover:text-yellow-500 transition flex-shrink-0">
        {watched ? <StarIcon className="w-3.5 h-3.5 text-yellow-500" /> : <StarOutline className="w-3.5 h-3.5" />}
      </button>

      <div className="flex-1 min-w-0">
        {/* Row 1: Symbol + Status badge */}
        <div className="flex items-center gap-1.5">
          <span className="text-body font-medium truncate">{stock.symbol}</span>
          {resultDays != null && resultDays <= 3 && (
            <span className="text-label px-1 rounded bg-yellow-400/15 text-yellow-400 font-bold flex-shrink-0">
              RES{resultDays > 0 ? ` ${resultDays}d` : ''}
            </span>
          )}
          <div className="flex-1" />
          {stock.status && <span className={`text-label font-semibold flex-shrink-0 ${statusColor}`}>{stock.status}</span>}
        </div>
        {/* Row 2: Pattern name + Price + Change */}
        <div className="flex items-center gap-1.5">
        {/* Pattern name — primary pattern only, click stock to see all */}
        {stock.insight_code && (
          <span className="text-label text-[var(--text-muted)] truncate flex-1">
            {patternDisplayName(stock.insight_code)}
          </span>
        )}
          <AnimatedNumber value={stock.price} className="text-label font-mono flex-shrink-0"
            format={n => `₹${Math.round(n).toLocaleString('en-IN')}`} />
          {stock.change_pct !== null && (
            <AnimatedNumber value={stock.change_pct}
              className={`text-label font-mono flex-shrink-0 ${stock.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}
              format={n => `${n >= 0 ? '+' : ''}${n.toFixed(1)}%`} />
          )}
        </div>
      </div>
    </div>
  )
}
