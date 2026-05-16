'use client'

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { StarIcon } from '@heroicons/react/24/solid'
import { StarIcon as StarOutline } from '@heroicons/react/24/outline'
import StockChart from '../components/StockChart'
import AnimatedNumber from '../components/AnimatedNumber'
import FadeIn from '../components/FadeIn'
import { fetchCDN, fetchSymbolSignals } from '../lib/cdn'
import { supabase } from '../lib/supabase'
import { DERIVATIVES_UNIVERSE } from '../lib/derivativesUniverse'
import { addWatchlistSymbol, fetchUserWatchlist, removeWatchlistSymbol } from '../lib/user-api'
import { signalGrade } from '../lib/constants'
import { StockListItem, StockRow } from '../scan/components/StockListItem'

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
  ml_score?: number | null
}

function parseLocalDate(dateStr: string): Date {
  const [year, month, day] = dateStr.split('-').map(Number)
  return new Date(year, (month || 1) - 1, day || 1)
}

function isCoreFnOSurferSignal(sig: SignalDetail | null | undefined): boolean {
  const emaPeriod = sig?.drawing?.ema_period
  return Boolean(sig?.pattern?.startsWith('Surfer') && (emaPeriod === 10 || emaPeriod === 20))
}

function hasMinFnODaysAboveEma(sig: SignalDetail | null | undefined, minDays = 4): boolean {
  return Number(sig?.drawing?.days_above_ema || 0) >= minDays
}

function fnoExtensionThreshold(emaPeriod: number | null): number {
  if (emaPeriod === 10) return 3
  if (emaPeriod === 20) return 5
  return 4
}

function fnoReadyDistanceThreshold(emaPeriod: number | null): number {
  if (emaPeriod === 10) return 1.5
  if (emaPeriod === 20) return 2.5
  return 2
}

type FnOState = 'READY' | 'WATCH' | 'EXTENDED' | 'BROKEN'

function useWatchlist() {
  const [list, setList] = useState<string[]>([])

  useEffect(() => {
    let active = true
    fetchUserWatchlist()
      .then(data => { if (active) setList(data.symbols || []) })
      .catch(() => { if (active) setList([]) })
    return () => { active = false }
  }, [])

  const toggle = useCallback(async (sym: string) => {
    const { getSession, signIn } = await import('next-auth/react')
    const session = await getSession()
    if (!session?.user) {
      signIn('google')
      return
    }

    setList(prev => {
      if (prev.includes(sym)) {
        removeWatchlistSymbol(sym).catch(() => setList(curr => curr.includes(sym) ? curr : [...curr, sym]))
        return prev.filter(s => s !== sym)
      }
      addWatchlistSymbol(sym).catch(() => setList(curr => curr.filter(s => s !== sym)))
      return [...prev, sym]
    })
  }, [])

  return { list, has: (sym: string) => list.includes(sym), toggle }
}

function formatTimestamp(timestamp: string): string {
  try {
    return new Date(timestamp).toLocaleDateString('en-IN', {
      day: 'numeric',
      month: 'short',
      hour: 'numeric',
      minute: '2-digit',
      hour12: true,
    })
  } catch {
    return timestamp
  }
}

function formatSurferSetup(emaPeriod: number | null, surferStatus: string | null): string | null {
  if (!emaPeriod) return null
  const action =
    surferStatus === 'ENTRY' ? 'retest' :
    surferStatus === 'NEAR_EMA' ? 'rebound' :
    surferStatus === 'SURFING' ? 'support' :
    surferStatus === 'EXIT' ? 'break' :
    'setup'
  return `${emaPeriod} EMA ${action}`
}

function DerivativesPageInner() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const watchlist = useWatchlist()
  const [stocks, setStocks] = useState<StockRow[]>([])
  const [selected, setSelected] = useState<string | null>(() => searchParams.get('symbol'))
  const [signals, setSignals] = useState<SignalDetail[]>([])
  const [activeSignals, setActiveSignals] = useState<Set<number>>(new Set())
  const [loading, setLoading] = useState(true)
  const [signalsLoading, setSignalsLoading] = useState(false)
  const [showDetails, setShowDetails] = useState(false)
  const [panelOpen, setPanelOpen] = useState(true)
  const [sortBy, setSortBy] = useState<'status' | 'score' | 'change_pct' | 'symbol'>('status')
  const [mode, setMode] = useState<'READY' | 'WATCH' | 'EXTENDED' | 'BROKEN' | 'ALL'>('READY')
  const [metadata, setMetadata] = useState<{ last_scan?: string }>({})
  const [selectedFund, setSelectedFund] = useState<any>(null)

  const cdnPrices = useRef<Map<string, any>>(new Map())
  const cdnSignals = useRef<Map<string, any[]>>(new Map())
  const cdnFundamentals = useRef<Map<string, any>>(new Map())
  const cdnResults = useRef<Map<string, { meeting_date: string; days: number }>>(new Map())
  const cdnLoaded = useRef(false)
  const cdnLoading = useRef<Promise<void> | null>(null)
  const loadCDNData = useCallback(async () => {
    if (cdnLoaded.current) return
    if (cdnLoading.current) return cdnLoading.current
    cdnLoading.current = (async () => {
      const [prices, signalsData, funds, results, meta] = await Promise.all([
        fetchCDN<any[]>('api/prices.json'),
        fetchCDN<any[]>('api/signals.json'),
        fetchCDN<any[]>('api/fundamentals.json'),
        fetchCDN<any[]>('api/results.json').catch(() => []),
        fetchCDN<any>('api/meta.json').catch(() => ({})),
      ])

      for (const row of prices) cdnPrices.current.set(row.symbol, row)
      for (const row of signalsData) {
        const arr = cdnSignals.current.get(row.symbol) || []
        arr.push(row)
        cdnSignals.current.set(row.symbol, arr)
      }
      for (const row of funds) cdnFundamentals.current.set(row.symbol, row)
      setMetadata(meta || {})

      const now = new Date()
      now.setHours(0, 0, 0, 0)
      for (const row of results) {
        try {
          const d = parseLocalDate(row.meeting_date)
          const days = Math.round((d.getTime() - now.getTime()) / 86400000)
          if (days >= 0 && days <= 7) cdnResults.current.set(row.symbol, { meeting_date: row.meeting_date, days })
        } catch {}
      }

      cdnLoaded.current = true
    })()
    return cdnLoading.current
  }, [])

  const fetchUniverseRows = useCallback(async () => {
    await loadCDNData()

    let rows: StockRow[] = []
    for (let i = 0; i < DERIVATIVES_UNIVERSE.length; i += 50) {
      const symbols = DERIVATIVES_UNIVERSE.slice(i, i + 50)
      let priceData: any[] = []
      let signalData: any[] = []
      let fundData: any[] = []

      if (cdnLoaded.current) {
        priceData = symbols.map(s => cdnPrices.current.get(s)).filter(Boolean)
        signalData = symbols.flatMap(s => cdnSignals.current.get(s) || [])
        fundData = symbols.map(s => cdnFundamentals.current.get(s)).filter(Boolean)
      } else {
        const [p, s, f] = await Promise.all([
          supabase.from('prices').select('symbol, close, prev_close').in('symbol', symbols),
          supabase.from('signals').select('symbol, signal_type, pattern, confidence, drawing, buy_price, ml_score').in('symbol', symbols).order('confidence', { ascending: false }).limit(symbols.length * 3),
          supabase.from('fundamentals').select('symbol, market_cap, pe_ratio, fundamental_score').in('symbol', symbols),
        ])
        priceData = p.data || []
        signalData = s.data || []
        fundData = f.data || []
      }

      const priceMap = new Map<string, any>()
      const patternMap = new Map<string, any>()
      const surferMap = new Map<string, any>()
      const fundMap = new Map<string, any>()

      for (const row of priceData) priceMap.set(row.symbol, row)
      for (const row of fundData) fundMap.set(row.symbol, row)
      for (const row of signalData) {
        if (isCoreFnOSurferSignal(row)) {
          if (!surferMap.has(row.symbol)) surferMap.set(row.symbol, row)
        } else if (!patternMap.has(row.symbol)) {
          patternMap.set(row.symbol, row)
        }
      }

      const chunkRows = symbols.map(symbol => {
        const pat = patternMap.get(symbol)
        const surf = surferMap.get(symbol)
        const primary = surf || pat
        const surferStatus = surf?.drawing?.status ?? null
        const surferEmaPeriod = surf?.drawing?.ema_period ?? null
        const surferDistance = surf?.drawing?.distance_pct ?? null
        const surferDaysAbove = Number(surf?.drawing?.days_above_ema || 0)
        const stage2Weeks = Math.max(
          Number(primary?.confirmations?.stage2_weeks || 0),
          Number(surf?.confirmations?.stage2_weeks || 0),
          Number(pat?.confirmations?.stage2_weeks || 0),
        )
        const isStage2 = stage2Weeks > 0
        const px = priceMap.get(symbol)
        const fund = fundMap.get(symbol)
        const change = px?.prev_close ? ((px.close - px.prev_close) / px.prev_close) * 100 : null
        const isBroken = Boolean(
          surf?.signal_type === 'SELL' ||
          surferStatus === 'EXIT' ||
          pat?.signal_type === 'SELL' ||
          pat?.drawing?.status === 'BREAKDOWN'
        )
        const isCoreSurfer = Boolean(
          surf &&
          surf.signal_type === 'BUY' &&
          (surferEmaPeriod === 10 || surferEmaPeriod === 20)
        )
        const isExtended = Boolean(
          isCoreSurfer &&
          surferDistance != null &&
          surferDistance > fnoExtensionThreshold(surferEmaPeriod)
        )
        const isActionableBase = Boolean(
          isCoreSurfer &&
          isStage2 &&
          hasMinFnODaysAboveEma(surf, 4)
        )
        const isReady = Boolean(
          isActionableBase &&
          !isExtended &&
          (
            surferStatus === 'ENTRY' ||
            (surferStatus === 'NEAR_EMA' &&
             surferDistance != null &&
             surferDistance <= fnoReadyDistanceThreshold(surferEmaPeriod))
          )
        )
        const isWatch = Boolean(
          isActionableBase &&
          !isExtended &&
          !isReady &&
          (surferStatus === 'NEAR_EMA' || surferStatus === 'SURFING' || surferStatus === 'ENTRY')
        )
        const fnoState: FnOState | null =
          isBroken ? 'BROKEN' :
          isExtended ? 'EXTENDED' :
          isReady ? 'READY' :
          isWatch ? 'WATCH' :
          null
        const urgency = fnoState === 'READY' ? 5 : fnoState === 'WATCH' ? 4 : fnoState === 'EXTENDED' ? 3 : fnoState === 'BROKEN' ? 1 : 0

        return {
          symbol,
          score: primary?.confidence ?? null,
          signal: primary?.signal_type ?? null,
          insight_code: primary?.pattern ?? null,
          price: px?.close ?? null,
          change_pct: change ? Math.round(change * 100) / 100 : null,
          status: fnoState,
          surfer_status: surferStatus,
          is_surfer: !!surf,
          urgency,
          market_cap: fund?.market_cap ?? null,
          pe_ratio: fund?.pe_ratio ?? null,
          fundamental_score: fund?.fundamental_score ?? null,
          meta: {
            fno_state: fnoState,
            ema_period: surferEmaPeriod,
            stage2: isStage2,
            stage2_weeks: stage2Weeks,
            days_above_ema: surferDaysAbove || null,
            weeks_above_ema: surf?.drawing?.weeks_above_ema ?? null,
            distance_pct: typeof surferDistance === 'number' ? surferDistance : null,
            entry_price: surf?.buy_price ?? primary?.buy_price ?? null,
            stop_loss: surf?.stop_loss ?? primary?.stop_loss ?? null,
            ready: fnoState === 'READY',
          },
        } satisfies StockRow
      })

      rows = rows.concat(chunkRows)
    }

    setStocks(rows)
    if (!selected) {
      const first = rows.find(row => row.meta?.fno_state === 'READY' || row.meta?.fno_state === 'WATCH') || rows.find(row => row.meta?.fno_state) || rows[0]
      if (first) setSelected(first.symbol)
    }
    setLoading(false)
  }, [loadCDNData, selected])

  useEffect(() => { loadCDNData() }, [loadCDNData])
  useEffect(() => { fetchUniverseRows() }, [fetchUniverseRows])

  const fetchSignals = useCallback(async (sym: string) => {
    setSignalsLoading(true)
    setSignals([])
    setActiveSignals(new Set())
    setSelectedFund(null)
    try {
      let allSignals: any[] = []
      try {
        allSignals = await fetchSymbolSignals(sym)
      } catch {
        allSignals = cdnSignals.current.get(sym) || []
      }
      if (!allSignals.length) {
        const { data } = await supabase.from('signals')
          .select('*')
          .eq('symbol', sym)
          .order('detected_on', { ascending: false })
          .order('confidence', { ascending: false })
          .limit(20)
        allSignals = data || []
      }

      const deduped = new Map<string, any>()
      for (const sig of allSignals) if (!deduped.has(sig.pattern)) deduped.set(sig.pattern, sig)
      const nextSignals = Array.from(deduped.values()).sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0))
      const nextPrimarySignals = nextSignals.filter(sig => isCoreFnOSurferSignal(sig))
      setSignals(nextSignals)
      setSelectedFund(cdnFundamentals.current.get(sym) || null)
      setActiveSignals(nextPrimarySignals.length === 1 ? new Set([0]) : new Set())
    } finally {
      setSignalsLoading(false)
    }
  }, [])

  useEffect(() => {
    if (!selected) return
    fetchSignals(selected)
    router.replace(`/derivatives?symbol=${selected}`, { scroll: false })
  }, [selected, fetchSignals, router])

  const getSignalMeta = useCallback((symbol: string) => {
    const sigs = (cdnSignals.current.get(symbol) || []) as SignalDetail[]
    const surfer = sigs.find(sig => isCoreFnOSurferSignal(sig))
    const primary = sigs[0]
    const emaPeriod = surfer?.drawing?.ema_period ?? null
    const surferStatus = surfer?.drawing?.status ?? null
    const distancePct = typeof surfer?.drawing?.distance_pct === 'number' ? surfer.drawing.distance_pct : null
    const daysAboveEma = Number(surfer?.drawing?.days_above_ema || 0)
    const stage2Weeks = Math.max(...sigs.map(sig => Number(sig.confirmations?.stage2_weeks || 0)), 0)
    const isStage2 = stage2Weeks > 0
    const isBroken = sigs.some(sig =>
      sig.signal_type === 'SELL' ||
      sig.drawing?.status === 'EXIT' ||
      sig.drawing?.status === 'BREAKDOWN'
    )
    const isActionableBase = Boolean(
      surfer &&
      surfer.signal_type === 'BUY' &&
      isStage2 &&
      (emaPeriod === 10 || emaPeriod === 20) &&
      hasMinFnODaysAboveEma(surfer, 4)
    )
    const isExtended = Boolean(
      isActionableBase &&
      distancePct != null &&
      distancePct > fnoExtensionThreshold(emaPeriod)
    )
    const isReady = Boolean(
      isActionableBase &&
      !isExtended &&
      (
        surferStatus === 'ENTRY' ||
        (surferStatus === 'NEAR_EMA' &&
         distancePct != null &&
         distancePct <= fnoReadyDistanceThreshold(emaPeriod))
      )
    )
    const isWatch = Boolean(
      isActionableBase &&
      !isExtended &&
      !isReady &&
      (surferStatus === 'NEAR_EMA' || surferStatus === 'SURFING' || surferStatus === 'ENTRY')
    )
    const fnoState: FnOState | null =
      isBroken ? 'BROKEN' :
      isExtended ? 'EXTENDED' :
      isReady ? 'READY' :
      isWatch ? 'WATCH' :
      null

    return {
      primary,
      surfer,
      emaPeriod,
      surferStatus,
      distancePct,
      daysAboveEma,
      stage2Weeks,
      isStage2,
      isReady,
      isWatch,
      isExtended,
      isBroken,
      fnoState,
    }
  }, [])

  const filtered = useMemo(() => {
    const base = stocks.filter(stock => {
      const meta = getSignalMeta(stock.symbol)
      if (mode === 'READY') return meta.fnoState === 'READY'
      if (mode === 'WATCH') return meta.isWatch || stock.status === 'WATCH'
      if (mode === 'EXTENDED') return meta.fnoState === 'EXTENDED'
      if (mode === 'BROKEN') return meta.fnoState === 'BROKEN'
      if (mode === 'ALL') return true
      return true
    })

    const STATUS_RANK: Record<string, number> = { READY: 6, WATCH: 5, EXTENDED: 4, BROKEN: 1 }
    return [...base].sort((a, b) => {
      if (sortBy === 'symbol') return a.symbol.localeCompare(b.symbol)
      if (sortBy === 'change_pct') return (b.change_pct ?? -999) - (a.change_pct ?? -999)
      if (sortBy === 'score') return (b.score ?? -999) - (a.score ?? -999)
      if ((b.meta?.ready ? 1 : 0) !== (a.meta?.ready ? 1 : 0)) return (b.meta?.ready ? 1 : 0) - (a.meta?.ready ? 1 : 0)
      const ra = STATUS_RANK[a.meta?.fno_state || ''] || 0
      const rb = STATUS_RANK[b.meta?.fno_state || ''] || 0
      if (ra !== rb) return rb - ra
      const da = a.meta?.distance_pct ?? 999
      const db = b.meta?.distance_pct ?? 999
      if (da !== db) return da - db
      const ea = a.meta?.ema_period ?? 999
      const eb = b.meta?.ema_period ?? 999
      if (ea !== eb) return ea - eb
      const wa = a.meta?.days_above_ema ?? 0
      const wb = b.meta?.days_above_ema ?? 0
      if (wa !== wb) return wb - wa
      const sa = a.meta?.stage2_weeks ?? 0
      const sb = b.meta?.stage2_weeks ?? 0
      if (sa !== sb) return sb - sa
      return (b.score ?? -999) - (a.score ?? -999)
    })
  }, [stocks, mode, sortBy, getSignalMeta])

  const modeCounts = useMemo(() => {
    const counts = {
      READY: 0,
      WATCH: 0,
      EXTENDED: 0,
      BROKEN: 0,
      ALL: stocks.length,
    }
    for (const stock of stocks) {
      const meta = getSignalMeta(stock.symbol)
      if (meta.fnoState === 'READY') counts.READY += 1
      if (meta.fnoState === 'WATCH') counts.WATCH += 1
      if (meta.fnoState === 'EXTENDED') counts.EXTENDED += 1
      if (meta.fnoState === 'BROKEN') counts.BROKEN += 1
    }
    return counts
  }, [stocks, getSignalMeta])

  const selectedStock = stocks.find(s => s.symbol === selected) || null
  const selectedMeta = selectedStock ? getSignalMeta(selectedStock.symbol) : null
  const primarySignals = useMemo(() => signals.filter(sig => isCoreFnOSurferSignal(sig)), [signals])
  const confluenceSignals = useMemo(() => signals.filter(sig => !primarySignals.includes(sig)), [signals, primarySignals])

  if (loading) {
    return <div className="flex items-center justify-center h-[80vh] text-gray-500">Loading derivatives universe...</div>
  }

  return (
    <div className="flex h-[calc(100vh-48px)] overflow-hidden relative pb-[44px] md:pb-0">
      <div className="md:hidden fixed bottom-0 left-0 right-0 z-50 bg-[var(--bg)] border-t border-[var(--border)] flex">
        <button onClick={() => setPanelOpen(false)} className={`flex-1 py-2.5 text-label font-medium ${!panelOpen ? 'text-accent' : 'text-[var(--text-muted)]'}`}>Chart</button>
        <button onClick={() => setPanelOpen(true)} className={`flex-1 py-2.5 text-label font-medium ${panelOpen ? 'text-accent' : 'text-[var(--text-muted)]'}`}>F&O List</button>
      </div>

      <div className={`${panelOpen ? 'translate-x-0' : 'translate-x-full'} md:translate-x-0 transition-transform duration-200 fixed md:static inset-y-[48px] right-0 z-40 w-[85vw] md:w-[360px] flex-shrink-0 border-l border-[var(--border)] flex flex-col bg-[var(--bg)] order-2`}>
        <div className="px-3 py-2 border-b border-[var(--border)]">
          <div className="flex items-center gap-2">
            <div>
              <div className="text-[10px] uppercase tracking-[0.18em] text-[var(--text-muted)]">Derivatives</div>
              <div className="text-sm font-semibold">Futures & Options Universe</div>
            </div>
            <div className="ml-auto text-[11px] text-[var(--text-muted)]">{DERIVATIVES_UNIVERSE.length} stocks</div>
          </div>
          <div className="mt-2 flex gap-1 flex-wrap">
            {([
              ['READY', 'Ready Now'],
              ['WATCH', 'On Watch'],
              ['EXTENDED', 'Extended'],
              ['BROKEN', 'Broken'],
              ['ALL', 'All F&O'],
            ] as const).map(([tab, label]) => (
              <button
                key={tab}
                onClick={() => setMode(tab as typeof mode)}
                className={`px-2.5 py-1 rounded-md text-label font-medium transition ${mode === tab ? 'bg-[var(--surface-light)] text-[var(--text)]' : 'text-[var(--text-muted)] hover:text-[var(--text)]'}`}
              >
                {label} <span className="opacity-60">{modeCounts[tab as keyof typeof modeCounts]}</span>
              </button>
            ))}
            <div className="ml-auto">
              <button
                onClick={() => setSortBy(prev => prev === 'status' ? 'score' : prev === 'score' ? 'change_pct' : prev === 'change_pct' ? 'symbol' : 'status')}
                className="px-2 py-1 rounded-md text-label text-[var(--text-muted)] hover:text-[var(--text)]"
                title={`Sort: ${sortBy}`}
              >
                Sort
              </button>
            </div>
          </div>
          {metadata.last_scan && <div className="mt-1 text-label text-[var(--text-muted)]">Updated: {formatTimestamp(metadata.last_scan)}</div>}
        </div>

        <div className="flex-1 overflow-y-auto">
          {filtered.map((stock, index) => (
            <FadeIn key={stock.symbol} delay={Math.min(index * 15, 180)}>
              <StockListItem
                stock={stock}
                selected={selected === stock.symbol}
                onSelect={sym => { setSelected(sym); setPanelOpen(false) }}
                watched={watchlist.has(stock.symbol)}
                onToggleWatch={watchlist.toggle}
                resultDays={cdnResults.current.get(stock.symbol)?.days}
                variant="derivatives"
              />
            </FadeIn>
          ))}
          {filtered.length === 0 && <div className="text-center py-8 text-[var(--text-muted)] text-title">No derivatives stocks match this view</div>}
        </div>
      </div>

      <div className="flex-1 flex flex-col overflow-hidden order-1">
        {selectedStock ? (
          <>
            <div className="border-b border-[var(--border)] bg-[var(--surface)] flex-shrink-0">
              <div className="flex items-center gap-2 px-3 py-1.5 cursor-pointer hover:bg-[var(--surface-light)]/50 transition" onClick={() => setShowDetails(v => !v)}>
                <button onClick={e => { e.stopPropagation(); watchlist.toggle(selectedStock.symbol) }} className="text-yellow-500/40 hover:text-yellow-500 transition flex-shrink-0">
                  {watchlist.has(selectedStock.symbol) ? <StarIcon className="w-3.5 h-3.5 text-yellow-500" /> : <StarOutline className="w-3.5 h-3.5" />}
                </button>
                <span className="font-semibold text-body">{selectedStock.symbol}</span>
                {selectedStock.price != null && <AnimatedNumber value={selectedStock.price} className="font-mono text-body" format={n => `₹${n.toLocaleString('en-IN', { minimumFractionDigits: 1 })}`} />}
                {selectedStock.change_pct != null && <AnimatedNumber value={selectedStock.change_pct} className={`font-mono text-body ${selectedStock.change_pct >= 0 ? 'text-bull' : 'text-bear'}`} format={n => `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`} />}
                {formatSurferSetup(selectedMeta?.emaPeriod ?? null, selectedMeta?.surferStatus ?? null) && (
                  <span className="px-1.5 py-0.5 rounded text-label font-bold bg-[var(--surface-light)] text-[var(--text)]">
                    {formatSurferSetup(selectedMeta?.emaPeriod ?? null, selectedMeta?.surferStatus ?? null)}
                  </span>
                )}
                {selectedMeta?.isStage2 && <span className="px-1.5 py-0.5 rounded text-label font-bold bg-bull/15 text-bull">Stage 2</span>}
                {selectedStock.meta?.days_above_ema ? (
                  <span className={`px-1.5 py-0.5 rounded text-label font-bold ${selectedStock.meta.days_above_ema >= 4 ? 'bg-bull/15 text-bull' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'}`}>
                    Above EMA {selectedStock.meta.days_above_ema}d
                  </span>
                ) : null}
                <span className="ml-auto text-label text-[var(--text-muted)]">{selectedMeta?.fnoState === 'READY' ? 'Ready now' : selectedMeta?.fnoState === 'WATCH' ? 'On watch' : selectedMeta?.fnoState === 'EXTENDED' ? 'Extended' : selectedMeta?.fnoState === 'BROKEN' ? 'Broken' : selectedStock.surfer_status || 'F&O'}</span>
              </div>
              {showDetails && (
                <div className="border-t border-[var(--border)]/50 px-3 py-2">
                  <div className="grid grid-cols-3 md:grid-cols-4 gap-x-4 gap-y-1.5 text-body">
                    {selectedStock.market_cap != null && <div><span className="text-[var(--text-muted)] text-label">Market Cap</span><br /><span className="font-mono">₹{(selectedStock.market_cap / 10000000).toLocaleString('en-IN', { maximumFractionDigits: 0 })} Cr</span></div>}
                    {selectedStock.pe_ratio != null && <div><span className="text-[var(--text-muted)] text-label">PE</span><br /><span className="font-mono">{selectedStock.pe_ratio}</span></div>}
                    {selectedStock.fundamental_score != null && selectedStock.fundamental_score > 0 && <div><span className="text-[var(--text-muted)] text-label">F-Score</span><br /><span className={`font-mono font-bold ${selectedStock.fundamental_score >= 4 ? 'text-bull' : ''}`}>{selectedStock.fundamental_score}/5</span></div>}
                    {selectedMeta?.stage2Weeks ? <div><span className="text-[var(--text-muted)] text-label">Stage 2</span><br /><span className="font-mono text-bull">{selectedMeta.stage2Weeks}w</span></div> : null}
                    {selectedStock.meta?.days_above_ema ? <div><span className="text-[var(--text-muted)] text-label">Above EMA</span><br /><span className={`font-mono ${selectedStock.meta.days_above_ema >= 4 ? 'text-bull' : ''}`}>{selectedStock.meta.days_above_ema}d</span></div> : null}
                    {selectedMeta?.emaPeriod ? <div><span className="text-[var(--text-muted)] text-label">Surfer EMA</span><br /><span className="font-mono">{selectedMeta.emaPeriod}</span></div> : null}
                    {selectedMeta?.surferStatus ? <div><span className="text-[var(--text-muted)] text-label">EMA State</span><br /><span className="font-mono">{selectedMeta.surferStatus}</span></div> : null}
                    {selectedStock.meta?.distance_pct != null ? <div><span className="text-[var(--text-muted)] text-label">From EMA</span><br /><span className="font-mono">{selectedStock.meta.distance_pct > 0 ? '+' : ''}{selectedStock.meta.distance_pct.toFixed(1)}%</span></div> : null}
                    {selectedStock.meta?.entry_price != null ? <div><span className="text-[var(--text-muted)] text-label">Entry</span><br /><span className="font-mono">₹{selectedStock.meta.entry_price}</span></div> : null}
                    {selectedStock.meta?.stop_loss != null ? <div><span className="text-[var(--text-muted)] text-label">Stop</span><br /><span className="font-mono">₹{selectedStock.meta.stop_loss}</span></div> : null}
                    {selectedFund?.sector && <div><span className="text-[var(--text-muted)] text-label">Sector</span><br /><span>{selectedFund.sector}</span></div>}
                  </div>
                  <div className="mt-3 rounded-lg border border-[var(--border)]/60 bg-[var(--surface-light)]/30 p-3">
                    <div className="text-label uppercase tracking-[0.16em] text-[var(--text-muted)]">Decision</div>
                    <div className="mt-1 text-body">
                      {selectedMeta?.fnoState === 'READY' ? 'Tradeable now: setup is near support, in Stage 2, and has held above EMA long enough.' :
                       selectedMeta?.fnoState === 'WATCH' ? 'Structure is valid but not at the best entry yet. Monitor for a tighter EMA retest.' :
                       selectedMeta?.fnoState === 'EXTENDED' ? 'Trend is intact but price is stretched above EMA. Avoid chasing and wait for support to come closer.' :
                       selectedMeta?.fnoState === 'BROKEN' ? 'Setup is invalid or has lost support. Avoid fresh longs until structure rebuilds.' :
                       'No primary F&O setup right now.'}
                    </div>
                  </div>
                </div>
              )}
            </div>

            <div className="flex-1 min-h-0 p-2 md:min-h-[400px]">
              {(() => {
                const firstActive = activeSignals.size > 0 ? Math.min(...Array.from(activeSignals)) : null
                const sig = firstActive != null ? primarySignals[firstActive] : primarySignals[0] || signals[0]
                return (
                  <StockChart
                    key={selectedStock.symbol}
                    symbol={selectedStock.symbol}
                    activeSignalPattern={sig?.pattern}
                    showPatternOverlaysDefault={false}
                    overlayLines={sig ? [
                      ...(sig.target_price ? [{ price: sig.target_price, color: '#22c55e', label: 'Target' }] : []),
                      ...(sig.stop_loss ? [{ price: sig.stop_loss, color: '#ef4444', label: 'SL' }] : []),
                      ...(sig.buy_price ? [{ price: sig.buy_price, color: '#3b82f6', label: 'Entry' }] : []),
                    ] : undefined}
                  />
                )
              })()}
            </div>

            <div className="border-t border-[var(--border)] bg-[var(--surface)] flex-shrink-0 overflow-y-auto" style={{ maxHeight: '28vh' }}>
              {signalsLoading && <div className="px-4 py-3 text-label text-[var(--text-muted)]">Loading signals...</div>}
              {!signalsLoading && primarySignals.length === 0 && <div className="px-4 py-3 text-label text-[var(--text-muted)]">No primary F&O setup on this stock.</div>}
              {primarySignals.map((sig, i) => {
                const isOpen = activeSignals.has(i)
                const ml = sig.ml_score ?? sig.confidence
                const score = ml == null ? null : (sig.signal_type === 'SELL' ? 1 - ml : ml)
                const grade = score == null ? null : signalGrade(score)
                const setupLabel = formatSurferSetup(sig.drawing?.ema_period ?? null, sig.drawing?.status ?? null) || sig.pattern
                return (
                  <div key={`${sig.pattern}-${i}`} className="border-b border-[var(--border)] last:border-b-0">
                    <div className="flex items-center gap-3 px-4 py-2 cursor-pointer hover:bg-[var(--surface-light)]/50 text-title" onClick={() => setActiveSignals(prev => {
                      const next = new Set(prev)
                      next.has(i) ? next.delete(i) : next.add(i)
                      return next
                    })}>
                      <span className="text-body text-[var(--text)]">{setupLabel}</span>
                      {sig.confirmations?.stage2_weeks > 0 && <span className="px-1.5 py-0.5 rounded text-label font-bold bg-bull/15 text-bull">Stage 2 {sig.confirmations.stage2_weeks}w</span>}
                      {sig.drawing?.days_above_ema > 0 && (
                        <span className={`px-1.5 py-0.5 rounded text-label font-bold ${sig.drawing.days_above_ema >= 4 ? 'bg-bull/15 text-bull' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'}`}>
                          Above EMA {sig.drawing.days_above_ema}d
                        </span>
                      )}
                      {grade && <span className={`text-body font-bold ${grade.color}`}>{grade.label}</span>}
                      <span className="text-[var(--text-muted)] text-body ml-auto">{sig.detected_on}</span>
                      <span className={`text-[var(--text-muted)] text-body transition ${isOpen ? 'rotate-180' : ''}`}>▼</span>
                    </div>
                    {isOpen && (
                      <div className="px-4 py-2 bg-[var(--surface-light)]/50 text-body">
                        <div className="grid grid-cols-4 gap-3">
                          {sig.buy_price && <div><span className="text-[var(--text-muted)] text-label">Entry</span><br /><span className="font-mono">₹{sig.buy_price}</span></div>}
                          {sig.target_price && <div><span className="text-[var(--text-muted)] text-label">Target</span><br /><span className="font-mono text-bull">₹{sig.target_price}</span></div>}
                          {sig.stop_loss && <div><span className="text-[var(--text-muted)] text-label">Stop Loss</span><br /><span className="font-mono text-bear">₹{sig.stop_loss}</span></div>}
                          {ml != null && <div><span className="text-[var(--text-muted)] text-label">{sig.ml_score != null ? 'ML' : 'Score'}</span><br /><span className="font-mono">{(ml * 100).toFixed(0)}%</span></div>}
                          {sig.drawing?.distance_pct != null && <div><span className="text-[var(--text-muted)] text-label">From EMA/Line</span><br /><span className="font-mono">{sig.drawing.distance_pct > 0 ? '+' : ''}{sig.drawing.distance_pct}%</span></div>}
                          {sig.confirmations?.stage2_weeks > 0 && <div><span className="text-[var(--text-muted)] text-label">Stage 2</span><br /><span className="font-mono">{sig.confirmations.stage2_weeks}w</span></div>}
                          {sig.drawing?.days_above_ema > 0 && <div><span className="text-[var(--text-muted)] text-label">Above EMA</span><br /><span className={`font-mono ${sig.drawing.days_above_ema >= 4 ? 'text-bull' : ''}`}>{sig.drawing.days_above_ema}d</span></div>}
                          {sig.risk_reward && <div><span className="text-[var(--text-muted)] text-label">R:R</span><br /><span className="font-mono">{sig.risk_reward.toFixed(1)}</span></div>}
                          <div><span className="text-[var(--text-muted)] text-label">Detected</span><br /><span>{sig.detected_on}</span></div>
                        </div>
                      </div>
                    )}
                  </div>
                )
              })}
              {!signalsLoading && confluenceSignals.length > 0 && (
                <details className="border-t border-[var(--border)]/80 bg-[var(--surface-light)]/30 px-4 py-3">
                  <summary className="cursor-pointer text-label uppercase tracking-[0.16em] text-[var(--text-muted)]">
                    Confluence
                  </summary>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {confluenceSignals.map((sig, i) => (
                      <span key={`${sig.pattern}-confluence-${i}`} className="px-2 py-1 rounded-md text-label bg-[var(--surface-light)] text-[var(--text-muted)]">
                        {sig.pattern}
                      </span>
                    ))}
                  </div>
                </details>
              )}
            </div>
          </>
        ) : (
          <div className="flex-1 flex items-center justify-center text-[var(--text-muted)]">Select an F&O stock</div>
        )}
      </div>
    </div>
  )
}

export default function DerivativesPage() {
  return <Suspense fallback={null}><DerivativesPageInner /></Suspense>
}
