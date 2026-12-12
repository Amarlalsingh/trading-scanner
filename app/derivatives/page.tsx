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

interface FnoPickSetup { name: string; label: string; reason: string; confirmed: boolean }
interface FnoPick {
  rank: number
  symbol: string
  side: 'LONG' | 'SHORT'
  tier?: 'A' | 'B' | 'WATCH'
  notes?: string[]
  repeat?: { first_date: string; entry: number; stop: number; gain_pct: number; times: number } | null
  score: number
  primary: string
  primary_label: string
  setups: FnoPickSetup[]
  plan: { entry: number; stop: number; risk_pct: number; t1?: number; t2?: number; max_days?: number | null; trail_pct?: number }
  context: {
    close: number | null
    momentum_rank: number | null
    rs_rank: number | null
    rvol: number | null
    atr_pct: number | null
    below_52w_high_pct?: number | null
    rs5?: number | null
    gap_pct?: number | null
    holds_lows?: boolean
    ema_ride?: boolean
    sector?: string | null
    sector_rank?: number | null
  }
}
interface TurnaroundRow {
  symbol: string
  signal_date: string
  days_ago: number
  close: number
  signal_close: number
  e200: number
  fall_pct: number
  off_low_pct: number
  since_signal_pct: number
  stop: number
  list_rank?: number | null
}
interface EmaFollower {
  symbol: string
  touches: number
  respect: number
  at_ema_today: boolean
  close: number
  e21: number
  dist_pct: number
  exit_below: number
}
interface MomentumRow {
  symbol: string
  status: 'NEW' | 'HOLD' | 'EXIT'
  rsi: number
  rsi_prev: number
  close: number
  entry_date?: string
  entry?: number
  gain_pct?: number
  weeks?: number
  mom12_pct?: number | null
  list_rank?: number | null
}
interface SectorRow {
  sector: string
  rank: number
  rank_month_ago: number | null
  stocks: number
  ret_1m: number
  ret_3m: number
  ret_6m: number
  vs_fno_1m: number
  vs_fno_3m: number
  vs_fno_6m: number
  above_50ema_pct: number
  leaders: string[]
}
interface FnoSectors {
  as_of: string | null
  of?: number
  fno_avg?: { '1m'?: number; '3m'?: number; '6m'?: number }
  rows: SectorRow[]
}
interface FnoMomentum {
  week_ending: string | null
  fresh: boolean
  new: MomentumRow[]
  exits: MomentumRow[]
  holding: MomentumRow[]
}
interface PositionRow {
  symbol: string
  status: 'OPEN' | 'SELL' | 'STOPPED' | 'CLOSED'
  pick_date: string
  entry: number
  stop: number
  high_close: number
  trail_level: number
  gain_pct: number
  days: number
  times: number
  buy_today?: boolean
  why?: 'stop' | 'trail'
  exit_date?: string
  exit_px?: number
  ret_pct?: number
}
interface FnoPositions { sell: PositionRow[]; stopped: PositionRow[]; open: PositionRow[]; closed: PositionRow[]; lookback: number }
interface FnoPicks {
  as_of: string
  for_session: string
  generated_at: string
  regime: { above50_pct: number | null; above200_pct: number | null; label: string }
  candidates: { long: number; short: number }
  longs: FnoPick[]
  shorts: FnoPick[]
  watch?: FnoPick[]
  ema_followers?: EmaFollower[]
  turnaround?: TurnaroundRow[]
  sectors?: FnoSectors
  momentum?: FnoMomentum
  positions?: FnoPositions | null
  backtest: { period: string; long: string; short: string; momentum?: string }
}

const TIER_BADGE: Record<string, { text: string; cls: string; title: string }> = {
  A: { text: '★ A', cls: 'bg-bull/20 text-bull', title: 'Volatile stock beating the F&O median over 5 days — strongest tier in the backtest' },
  B: { text: 'B', cls: 'bg-bull/10 text-bull', title: 'Calmer stock confirmed by a 1%+ gap-up' },
  WATCH: { text: 'WATCH', cls: 'bg-[var(--surface-light)] text-[var(--text-muted)]', title: 'Pattern only: below its 200 EMA, not on the top-60 momentum list, or missing the tier filters' },
}

function fmtPx(p: number | null | undefined): string {
  if (p == null) return '–'
  return p >= 1000
    ? `₹${p.toLocaleString('en-IN', { maximumFractionDigits: 0 })}`
    : `₹${p.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function fmtDay(iso: string): string {
  return parseLocalDate(iso).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })
}

function PickCard({ pick, selected, onSelect }: { pick: FnoPick; selected: boolean; onSelect: (sym: string) => void }) {
  const long = pick.side === 'LONG'
  return (
    <button
      onClick={() => onSelect(pick.symbol)}
      className={`w-full text-left px-3 py-2.5 border-b border-[var(--border)] transition hover:bg-[var(--surface-light)]/50 ${selected ? 'bg-[var(--surface-light)]' : ''}`}
    >
      <div className="flex items-center gap-2">
        <span className="w-4 text-label font-mono text-[var(--text-muted)]">{pick.rank}</span>
        <span className="font-semibold text-body">{pick.symbol}</span>
        {pick.tier === 'WATCH'
          ? null
          : <span className={`px-1.5 py-0.5 rounded text-label font-bold ${long ? 'bg-bull/15 text-bull' : 'bg-bear/15 text-bear'}`}>{long ? 'BUY' : 'SHORT'}</span>}
        {pick.tier && <span title={TIER_BADGE[pick.tier].title} className={`px-1.5 py-0.5 rounded text-label font-bold ${TIER_BADGE[pick.tier].cls}`}>{TIER_BADGE[pick.tier].text}</span>}
        {pick.repeat && <span title="Still open from an earlier pick: if you bought then, keep that SL; if not, it is a fresh buy" className="px-1.5 py-0.5 rounded text-label font-bold bg-[#8b5cf6]/15 text-[#8b5cf6]">Again</span>}
        <span className="ml-auto font-mono text-label text-[var(--text-muted)]">{fmtPx(pick.context.close)}</span>
      </div>
      {pick.repeat && (
        <div className="mt-1 pl-6 text-label text-[#8b5cf6]">
          First picked {fmtDay(pick.repeat.first_date)} at {fmtPx(pick.repeat.entry)}, {pick.repeat.gain_pct >= 0 ? '+' : ''}{pick.repeat.gain_pct.toFixed(1)}% since · bought then? keep SL {fmtPx(pick.repeat.stop)}
        </div>
      )}
      <div className="mt-1 pl-6 text-label text-[var(--text)]">{pick.setups.slice(0, 3).map(s => s.label).join(' + ')}</div>
      <div className="mt-0.5 pl-6 text-label leading-snug text-[var(--text-muted)]">{pick.setups[0]?.reason}</div>
      <div className="mt-1 pl-6 flex flex-wrap gap-x-3 text-label font-mono">
        <span>{long ? 'Open, ref' : 'Below'} {fmtPx(pick.plan.entry)}</span>
        <span className="text-bear">SL {fmtPx(pick.plan.stop)}</span>
        {pick.plan.t1 != null
          ? <span className="text-bull">T1 {fmtPx(pick.plan.t1)}</span>
          : pick.plan.trail_pct != null && <span className="text-bull">Trail {pick.plan.trail_pct}% off high</span>}
      </div>
    </button>
  )
}

const POS_BADGE: Record<PositionRow['status'], { text: string; cls: string }> = {
  SELL: { text: 'SELL', cls: 'bg-bear/15 text-bear' },
  STOPPED: { text: 'SL HIT', cls: 'bg-bear/15 text-bear' },
  OPEN: { text: 'HOLD', cls: 'bg-bull/10 text-bull' },
  CLOSED: { text: 'CLOSED', cls: 'bg-[var(--surface-light)] text-[var(--text-muted)]' },
}

function PositionRowView({ p, selected, onSelect }: { p: PositionRow; selected: boolean; onSelect: (sym: string) => void }) {
  const g = p.status === 'CLOSED' ? (p.ret_pct ?? p.gain_pct) : p.gain_pct
  return (
    <button
      onClick={() => onSelect(p.symbol)}
      className={`w-full text-left px-3 py-2 border-b border-[var(--border)] transition hover:bg-[var(--surface-light)]/50 ${selected ? 'bg-[var(--surface-light)]' : ''}`}
    >
      <div className="flex items-center gap-2">
        <span className="font-semibold text-body">{p.symbol}</span>
        <span className={`px-1.5 py-0.5 rounded text-label font-bold ${POS_BADGE[p.status].cls}`}>{POS_BADGE[p.status].text}</span>
        <span className={`ml-auto font-mono text-label ${g >= 0 ? 'text-bull' : 'text-bear'}`}>{g >= 0 ? '+' : ''}{g.toFixed(1)}%</span>
      </div>
      <div className="mt-0.5 text-label text-[var(--text-muted)]">
        Picked {fmtDay(p.pick_date)} at {fmtPx(p.entry)}
        {p.status === 'OPEN' && <> · SL {fmtPx(p.stop)} · sell on a close below {fmtPx(Math.max(p.trail_level, p.stop))}</>}
        {p.status === 'SELL' && <> · closed 15% below its highest close ({fmtPx(p.high_close)}): sell at the open{p.buy_today ? '; also a buy today, so holders may keep it with the new SL' : ''}</>}
        {p.status === 'STOPPED' && <> · traded below its SL {fmtPx(p.stop)} today: out if your SL order was in, otherwise sell at the open</>}
        {p.status === 'CLOSED' && p.exit_date && <> · {p.why === 'stop' ? 'SL hit' : 'trail exit'} {fmtDay(p.exit_date)} at {fmtPx(p.exit_px)}</>}
      </div>
    </button>
  )
}

function FollowerRow({ f, selected, onSelect }: { f: EmaFollower; selected: boolean; onSelect: (sym: string) => void }) {
  return (
    <button
      onClick={() => onSelect(f.symbol)}
      className={`w-full text-left px-3 py-2 border-b border-[var(--border)] transition hover:bg-[var(--surface-light)]/50 ${selected ? 'bg-[var(--surface-light)]' : ''}`}
    >
      <div className="flex items-center gap-2">
        <span className="font-semibold text-body">{f.symbol}</span>
        {f.at_ema_today && <span className="px-1.5 py-0.5 rounded text-label font-bold bg-[#3b82f6]/15 text-[#3b82f6]">At 21 EMA</span>}
        <span className="ml-auto font-mono text-label text-[var(--text-muted)]">{fmtPx(f.close)}</span>
      </div>
      <div className="mt-0.5 text-label text-[var(--text-muted)]">
        Held {Math.round(f.respect * 100)}% of {f.touches} pullbacks · {f.dist_pct >= 0 ? '+' : ''}{f.dist_pct.toFixed(1)}% from 21 EMA · exit below {fmtPx(f.exit_below)}
      </div>
    </button>
  )
}

function TurnaroundRowView({ r, selected, onSelect }: { r: TurnaroundRow; selected: boolean; onSelect: (sym: string) => void }) {
  return (
    <button
      onClick={() => onSelect(r.symbol)}
      className={`w-full text-left px-3 py-2 border-b border-[var(--border)] transition hover:bg-[var(--surface-light)]/50 ${selected ? 'bg-[var(--surface-light)]' : ''}`}
    >
      <div className="flex items-center gap-2">
        <span className="font-semibold text-body">{r.symbol}</span>
        <span className="px-1.5 py-0.5 rounded text-label font-bold bg-[#f59e0b]/15 text-[#f59e0b]">{r.days_ago === 0 ? 'Today' : `${r.days_ago}d ago`}</span>
        <span className={`ml-auto font-mono text-label ${r.since_signal_pct >= 0 ? 'text-bull' : 'text-bear'}`}>{r.since_signal_pct >= 0 ? '+' : ''}{r.since_signal_pct.toFixed(1)}% since</span>
      </div>
      <div className="mt-0.5 text-label text-[var(--text-muted)]">
        Back above its 200 EMA after a {r.fall_pct.toFixed(0)}% fall · {r.off_low_pct.toFixed(0)}% off the low
      </div>
    </button>
  )
}

const pct = (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(1)}%`

function SectorTable({ sec }: { sec: FnoSectors }) {
  const [open, setOpen] = useState(false)
  const rows = open ? sec.rows : sec.rows.slice(0, 6)
  return (
    <div className="border-b border-[var(--border)]">
      <div className="px-3 pt-3 pb-1 text-label uppercase tracking-[0.16em] text-[var(--text-muted)]" title="Equal-weight basket of each sector's F&O stocks vs the average of all F&O stocks, ranked on 1, 3 and 6-month relative strength">
        Sector strength{sec.fno_avg?.['3m'] != null && <span className="normal-case tracking-normal"> · F&amp;O avg {pct(sec.fno_avg['3m'])} in 3 months</span>}
      </div>
      <div className="px-3 pb-1 text-label text-[var(--text-muted)] leading-snug">Context only. Tested as a filter it did not improve the picks: early leaders often come from weak sectors.</div>
      <table className="w-full text-label">
        <thead>
          <tr className="text-[var(--text-muted)]">
            <th className="text-left font-normal px-3 py-1">#</th>
            <th className="text-left font-normal py-1">Sector</th>
            <th className="text-right font-normal py-1">3M</th>
            <th className="text-right font-normal py-1" title="3-month return minus the F&O average">vs F&amp;O</th>
            <th className="text-right font-normal px-3 py-1" title="Share of the sector's stocks above their 50 EMA">&gt;50 EMA</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(r => {
            const move = r.rank_month_ago != null ? r.rank_month_ago - r.rank : 0
            return (
              <tr key={r.sector} className="border-t border-[var(--border)]" title={`Leaders over 3 months: ${r.leaders.join(', ')} · 1M ${pct(r.ret_1m)} · 6M ${pct(r.ret_6m)} · ${r.stocks} stocks`}>
                <td className="px-3 py-1 font-mono">{r.rank}{move !== 0 && <span className={move > 0 ? 'text-bull' : 'text-bear'}>{move > 0 ? ' ▲' : ' ▼'}</span>}</td>
                <td className="py-1">{r.sector}</td>
                <td className={`py-1 text-right font-mono ${r.ret_3m >= 0 ? 'text-bull' : 'text-bear'}`}>{pct(r.ret_3m)}</td>
                <td className={`py-1 text-right font-mono ${r.vs_fno_3m >= 0 ? 'text-bull' : 'text-bear'}`}>{pct(r.vs_fno_3m)}</td>
                <td className="px-3 py-1 text-right font-mono">{Math.round(r.above_50ema_pct)}%</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      {sec.rows.length > 6 && (
        <button onClick={() => setOpen(o => !o)} className="w-full px-3 py-1.5 text-left text-label text-[var(--text-muted)] hover:text-[var(--text)]">
          {open ? 'Show top 6' : `Show all ${sec.rows.length} sectors`}
        </button>
      )}
    </div>
  )
}

const MOM_BADGE: Record<MomentumRow['status'], { text: string; cls: string }> = {
  NEW: { text: 'BUY', cls: 'bg-bull/15 text-bull' },
  HOLD: { text: 'HOLD', cls: 'bg-[#3b82f6]/15 text-[#3b82f6]' },
  EXIT: { text: 'SELL', cls: 'bg-bear/15 text-bear' },
}

function MomentumRowView({ m, selected, onSelect }: { m: MomentumRow; selected: boolean; onSelect: (sym: string) => void }) {
  return (
    <button
      onClick={() => onSelect(m.symbol)}
      className={`w-full text-left px-3 py-2 border-b border-[var(--border)] transition hover:bg-[var(--surface-light)]/50 ${selected ? 'bg-[var(--surface-light)]' : ''}`}
    >
      <div className="flex items-center gap-2">
        <span className="font-semibold text-body">{m.symbol}</span>
        <span className={`px-1.5 py-0.5 rounded text-label font-bold ${MOM_BADGE[m.status].cls}`}>{MOM_BADGE[m.status].text}</span>
        <span className="ml-auto font-mono text-label text-[var(--text-muted)]">{fmtPx(m.close)}</span>
      </div>
      <div className="mt-0.5 text-label text-[var(--text-muted)]">
        Weekly RSI {m.rsi_prev.toFixed(0)} → {m.rsi.toFixed(0)}
        {m.status === 'NEW' && m.mom12_pct != null && <> · 12M {m.mom12_pct >= 0 ? '+' : ''}{m.mom12_pct.toFixed(0)}%</>}
        {m.status !== 'NEW' && m.gain_pct != null && m.entry_date && (
          <> · <span className={m.gain_pct >= 0 ? 'text-bull' : 'text-bear'}>{m.gain_pct >= 0 ? '+' : ''}{m.gain_pct.toFixed(1)}%</span> since {fmtDay(m.entry_date)} ({m.weeks}w)</>
        )}
      </div>
    </button>
  )
}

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
  const [mode, setMode] = useState<'PICKS' | 'READY' | 'WATCH' | 'EXTENDED' | 'BROKEN' | 'ALL'>('PICKS')
  const [picks, setPicks] = useState<FnoPicks | null>(null)
  const picksRef = useRef<FnoPicks | null>(null)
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
      const [prices, signalsData, funds, results, meta, fnoPicks] = await Promise.all([
        fetchCDN<any[]>('api/prices.json'),
        fetchCDN<any[]>('api/signals.json'),
        fetchCDN<any[]>('api/fundamentals.json'),
        fetchCDN<any[]>('api/results.json').catch(() => []),
        fetchCDN<any>('api/meta.json').catch(() => ({})),
        fetchCDN<FnoPicks>('api/fno_picks.json').catch(() => null),
      ])
      picksRef.current = fnoPicks
      setPicks(fnoPicks)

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
      const topPick = picksRef.current?.longs?.[0]?.symbol || picksRef.current?.shorts?.[0]?.symbol
      if (topPick && rows.some(row => row.symbol === topPick)) {
        setSelected(topPick)
        setLoading(false)
        return
      }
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

  const pickMap = useMemo(() => {
    const m = new Map<string, FnoPick>()
    for (const p of [...(picks?.watch || []), ...(picks?.longs || []), ...(picks?.shorts || [])]) m.set(p.symbol, p)
    return m
  }, [picks])

  const followerMap = useMemo(() => {
    const m = new Map<string, EmaFollower>()
    for (const f of picks?.ema_followers || []) m.set(f.symbol, f)
    return m
  }, [picks])

  const turnMap = useMemo(() => {
    const m = new Map<string, TurnaroundRow>()
    for (const r of picks?.turnaround || []) m.set(r.symbol, r)
    return m
  }, [picks])

  const momentumMap = useMemo(() => {
    const m = new Map<string, MomentumRow>()
    const mo = picks?.momentum
    for (const r of [...(mo?.holding || []), ...(mo?.exits || []), ...(mo?.new || [])]) m.set(r.symbol, r)
    return m
  }, [picks])

  const modeCounts = useMemo(() => {
    const counts = {
      PICKS: (picks?.longs?.length || 0) + (picks?.shorts?.length || 0) + (picks?.momentum?.new?.length || 0),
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
  }, [stocks, getSignalMeta, picks])

  const selectedStock = stocks.find(s => s.symbol === selected) || null
  const selectedPick = selected ? pickMap.get(selected) || null : null
  const selectedFollower = selected ? followerMap.get(selected) || null : null
  const selectedMomentum = selected ? momentumMap.get(selected) || null : null
  const selectedTurn = selected ? turnMap.get(selected) || null : null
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
              ['PICKS', 'Top Picks'],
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
          {mode === 'PICKS' && (
            <div>
              {!picks && <div className="text-center py-8 text-[var(--text-muted)] text-title">No F&amp;O picks published yet</div>}
              {picks && (
                <>
                  <div className="px-3 py-2 border-b border-[var(--border)] text-label text-[var(--text-muted)] leading-snug">
                    For <span className="text-[var(--text)] font-medium">{fmtDay(picks.for_session)}</span> · from the {fmtDay(picks.as_of)} close
                    {picks.regime?.above50_pct != null && <> · breadth {picks.regime.above50_pct}% above 50 EMA ({picks.regime.label})</>}
                    {' · '}<a href="/derivatives/guide" className="text-accent hover:underline">How to trade these</a>
                  </div>
                  {picks.positions && (picks.positions.sell.length + picks.positions.stopped.length) > 0 && (
                    <>
                      <div className="px-3 pt-2 pb-1 text-label uppercase tracking-[0.16em] text-bear">Sell: exits from earlier buys</div>
                      {[...picks.positions.sell, ...picks.positions.stopped].map(p => (
                        <PositionRowView key={`X-${p.symbol}`} p={p} selected={selected === p.symbol} onSelect={sym => { setSelected(sym); setPanelOpen(false) }} />
                      ))}
                    </>
                  )}
                  {picks.longs.length > 0 && <div className="px-3 pt-2 pb-1 text-label uppercase tracking-[0.16em] text-bull">Buy setups</div>}
                  {picks.longs.map(p => (
                    <PickCard key={`L-${p.symbol}`} pick={p} selected={selected === p.symbol} onSelect={sym => { setSelected(sym); setPanelOpen(false) }} />
                  ))}
                  {picks.shorts.length > 0 && <div className="px-3 pt-3 pb-1 text-label uppercase tracking-[0.16em] text-bear">Short setups</div>}
                  {picks.shorts.map(p => (
                    <PickCard key={`S-${p.symbol}`} pick={p} selected={selected === p.symbol} onSelect={sym => { setSelected(sym); setPanelOpen(false) }} />
                  ))}
                  {picks.longs.length + picks.shorts.length === 0 && <div className="text-center py-8 text-[var(--text-muted)] text-title">No qualifying setups today</div>}
                  {picks.momentum && (picks.momentum.new.length + picks.momentum.exits.length + picks.momentum.holding.length) > 0 && (
                    <>
                      <div className="px-3 pt-3 pb-1 text-label uppercase tracking-[0.16em] text-bull" title="Buy when the weekly RSI(14) closes above 70 from at or below it; sell when a weekly close has RSI under 65">
                        Weekly momentum{picks.momentum.week_ending && <span className="normal-case tracking-normal text-[var(--text-muted)]"> · week ending {fmtDay(picks.momentum.week_ending)}</span>}
                      </div>
                      <div className="px-3 pb-1 text-label text-[var(--text-muted)] leading-snug">
                        Weekly RSI(14) closed above 70: buy at the next open. Sell after a weekly close with RSI under 65. Checked once a week, no fixed stop.
                      </div>
                      {[...picks.momentum.new, ...picks.momentum.exits, ...picks.momentum.holding].map(m => (
                        <MomentumRowView key={`M-${m.symbol}`} m={m} selected={selected === m.symbol} onSelect={sym => { setSelected(sym); setPanelOpen(false) }} />
                      ))}
                    </>
                  )}
                  {picks.positions && picks.positions.open.length > 0 && (
                    <>
                      <div className="px-3 pt-3 pb-1 text-label uppercase tracking-[0.16em] text-bull" title={`Every daily buy of the last ${picks.positions.lookback} sessions, followed under the exit rule; one position per stock`}>Held from earlier buys <span className="normal-case tracking-normal text-[var(--text-muted)]">· {picks.positions.open.length}</span></div>
                      <div className="px-3 pb-1 text-label text-[var(--text-muted)] leading-snug">Every earlier buy still open under the exit rule. Own one? Keep its SL order in, and sell at the open after a close below the level shown (15% under its highest close).</div>
                      {picks.positions.open.map(p => (
                        <PositionRowView key={`H-${p.symbol}`} p={p} selected={selected === p.symbol} onSelect={sym => { setSelected(sym); setPanelOpen(false) }} />
                      ))}
                      {picks.positions.closed.length > 0 && (
                        <details className="border-b border-[var(--border)]">
                          <summary className="px-3 py-2 text-label text-[var(--text-muted)] cursor-pointer">Recently closed ({picks.positions.closed.length})</summary>
                          {picks.positions.closed.map(p => (
                            <PositionRowView key={`C-${p.symbol}-${p.pick_date}`} p={p} selected={selected === p.symbol} onSelect={sym => { setSelected(sym); setPanelOpen(false) }} />
                          ))}
                        </details>
                      )}
                    </>
                  )}
                  {(picks.ema_followers?.length || 0) > 0 && (
                    <>
                      <div className="px-3 pt-3 pb-1 text-label uppercase tracking-[0.16em] text-[#3b82f6]" title="Stocks whose own pullbacks to the 21 EMA have held at least 75% of the time over the last year">21 EMA followers</div>
                      <div className="px-3 pb-1 text-label text-[var(--text-muted)] leading-snug">Trend-follow watch: buy near the 21 EMA, exit on a close below the line shown. A few big trends carried the backtest; most trades were small losses.</div>
                      {picks.ema_followers!.map(f => (
                        <FollowerRow key={`F-${f.symbol}`} f={f} selected={selected === f.symbol} onSelect={sym => { setSelected(sym); setPanelOpen(false) }} />
                      ))}
                    </>
                  )}
                  {(picks.sectors?.rows?.length || 0) > 0 && <SectorTable sec={picks.sectors!} />}
                  {(picks.turnaround?.length || 0) > 0 && (
                    <>
                      <div className="px-3 pt-3 pb-1 text-label uppercase tracking-[0.16em] text-[#f59e0b]" title="First close above the 200 EMA after spending most of 6 months below it, 25%+ off the 1-year high">Turnaround watch</div>
                      <div className="px-3 pb-1 text-label text-[var(--text-muted)] leading-snug">Research shortlist, not a buy signal. Back above the 200 EMA after a long fall. Over 15 years most of these failed (median trade −6%); a few doubled. Check the business before acting, and keep positions small.</div>
                      {picks.turnaround!.map(r => (
                        <TurnaroundRowView key={`T-${r.symbol}`} r={r} selected={selected === r.symbol} onSelect={sym => { setSelected(sym); setPanelOpen(false) }} />
                      ))}
                    </>
                  )}
                  {(picks.watch?.length || 0) > 0 && (
                    <>
                      <div className="px-3 pt-3 pb-1 text-label uppercase tracking-[0.16em] text-[var(--text-muted)]">Watchlist · pattern only</div>
                      {picks.watch!.map(p => (
                        <PickCard key={`W-${p.symbol}`} pick={p} selected={selected === p.symbol} onSelect={sym => { setSelected(sym); setPanelOpen(false) }} />
                      ))}
                    </>
                  )}
                  <div className="px-3 py-3 text-label text-[var(--text-muted)] leading-snug">
                    Buys and weekly momentum: only stocks on the month's top-60 momentum list, and buys only above the 200 EMA; enter at the next open, SL at the lowest low of the last 10 sessions, then sell on a close 15% below the highest close since entry. No target, no time limit; size by the risk %. Shorts: enter only through the trigger.
                    {' '}Backtest {picks.backtest.period}: {picks.backtest.long}.{picks.backtest.momentum ? ` ${picks.backtest.momentum}.` : ''} {picks.backtest.short}. Past results, not a promise; educational, not investment advice.
                  </div>
                </>
              )}
            </div>
          )}
          {mode !== 'PICKS' && filtered.map((stock, index) => (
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
          {mode !== 'PICKS' && filtered.length === 0 && <div className="text-center py-8 text-[var(--text-muted)] text-title">No derivatives stocks match this view</div>}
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
                {selectedPick && (
                  <span className={`px-1.5 py-0.5 rounded text-label font-bold ${selectedPick.side === 'LONG' ? 'bg-bull/15 text-bull' : 'bg-bear/15 text-bear'}`}>
                    {selectedPick.tier === 'WATCH' ? `Watch #${selectedPick.rank}` : `Top ${selectedPick.side === 'LONG' ? 'buy' : 'short'} #${selectedPick.rank}`}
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
                if (!selectedPick && selectedMomentum) {
                  return (
                    <StockChart
                      key={selectedStock.symbol}
                      symbol={selectedStock.symbol}
                      showPatternOverlaysDefault={false}
                      overlayLines={selectedMomentum.entry != null ? [{ price: selectedMomentum.entry, color: '#3b82f6', label: 'Entry' }] : undefined}
                    />
                  )
                }
                if (!selectedPick && !selectedFollower && selectedTurn) {
                  return (
                    <StockChart
                      key={selectedStock.symbol}
                      symbol={selectedStock.symbol}
                      showPatternOverlaysDefault={false}
                      overlayLines={[
                        { price: selectedTurn.e200, color: '#f59e0b', label: '200 EMA' },
                        { price: selectedTurn.stop, color: '#ef4444', label: '20-day low' },
                      ]}
                    />
                  )
                }
                if (!selectedPick && selectedFollower) {
                  return (
                    <StockChart
                      key={selectedStock.symbol}
                      symbol={selectedStock.symbol}
                      showPatternOverlaysDefault={false}
                      overlayLines={[
                        { price: selectedFollower.e21, color: '#3b82f6', label: '21 EMA' },
                        { price: selectedFollower.exit_below, color: '#ef4444', label: 'Exit below' },
                      ]}
                    />
                  )
                }
                if (selectedPick) {
                  const p = selectedPick.plan
                  return (
                    <StockChart
                      key={selectedStock.symbol}
                      symbol={selectedStock.symbol}
                      showPatternOverlaysDefault={false}
                      overlayLines={[
                        { price: p.entry, color: '#3b82f6', label: selectedPick.side === 'LONG' ? 'Ref (buy at open)' : 'Sell below' },
                        { price: p.stop, color: '#ef4444', label: 'SL' },
                        ...(p.t1 != null ? [{ price: p.t1, color: '#22c55e', label: 'T1' }] : []),
                        ...(p.t2 != null ? [{ price: p.t2, color: '#16a34a', label: 'T2' }] : []),
                      ]}
                    />
                  )
                }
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
              {selectedPick && (
                <div className="px-4 py-3 border-b border-[var(--border)]">
                  <div className="flex items-center gap-2">
                    <span className={`text-label uppercase tracking-[0.16em] ${selectedPick.tier === 'WATCH' ? 'text-[var(--text-muted)]' : selectedPick.side === 'LONG' ? 'text-bull' : 'text-bear'}`}>
                      {selectedPick.tier === 'WATCH' ? 'On the watchlist — pattern only, no proven edge' : `Why it's a ${selectedPick.side === 'LONG' ? 'buy' : 'short'} candidate`}
                    </span>
                    {picks && <span className="ml-auto text-label text-[var(--text-muted)]">for {fmtDay(picks.for_session)}</span>}
                  </div>
                  <ul className="mt-1.5 space-y-1 text-body">
                    {selectedPick.setups.map(s => (
                      <li key={s.name}><span className="font-medium">{s.label}:</span> <span className="text-[var(--text-muted)]">{s.reason}</span></li>
                    ))}
                    {selectedPick.repeat && (
                      <li><span className="font-medium">Picked again:</span> <span className="text-[var(--text-muted)]">first picked {fmtDay(selectedPick.repeat.first_date)} at {fmtPx(selectedPick.repeat.entry)} and still open ({selectedPick.repeat.gain_pct >= 0 ? '+' : ''}{selectedPick.repeat.gain_pct.toFixed(1)}%, buy signal {selectedPick.repeat.times} times since). If you bought then, keep holding with that SL ({fmtPx(selectedPick.repeat.stop)}); if not, this is a fresh buy with the SL below. Repeats tested no better or worse than first picks.</span></li>
                    )}
                    {selectedPick.notes && selectedPick.notes.length > 0 && (
                      <li><span className="font-medium">Context:</span> <span className="text-[var(--text-muted)]">{selectedPick.notes.join('; ')}</span></li>
                    )}
                  </ul>
                  <div className="mt-2 grid grid-cols-3 md:grid-cols-6 gap-3 text-body">
                    <div><span className="text-[var(--text-muted)] text-label">{selectedPick.side === 'LONG' ? 'Buy at open, ref' : 'Sell below'}</span><br /><span className="font-mono">{fmtPx(selectedPick.plan.entry)}</span></div>
                    <div><span className="text-[var(--text-muted)] text-label">Stop loss</span><br /><span className="font-mono text-bear">{fmtPx(selectedPick.plan.stop)}</span></div>
                    <div><span className="text-[var(--text-muted)] text-label">Risk</span><br /><span className="font-mono">{selectedPick.plan.risk_pct.toFixed(1)}%</span></div>
                    {selectedPick.plan.t1 != null
                      ? <div><span className="text-[var(--text-muted)] text-label">T1 / T2</span><br /><span className="font-mono text-bull">{fmtPx(selectedPick.plan.t1)} / {fmtPx(selectedPick.plan.t2)}</span></div>
                      : <div className="col-span-2"><span className="text-[var(--text-muted)] text-label">Exit</span><br /><span className="text-bull">Close {selectedPick.plan.trail_pct ?? 15}% below the highest close</span></div>}
                    {selectedPick.context.sector && <div><span className="text-[var(--text-muted)] text-label">Sector</span><br /><span>{selectedPick.context.sector}{selectedPick.context.sector_rank != null && picks?.sectors?.of ? ` · #${selectedPick.context.sector_rank} of ${picks.sectors.of}` : ''}</span></div>}
                    {selectedPick.context.momentum_rank != null && <div><span className="text-[var(--text-muted)] text-label">12M {selectedPick.side === 'LONG' ? 'momentum' : 'weakness'}</span><br /><span className="font-mono">{selectedPick.context.momentum_rank}/100</span></div>}
                    {selectedPick.context.rvol != null && <div><span className="text-[var(--text-muted)] text-label">Volume</span><br /><span className="font-mono">{selectedPick.context.rvol.toFixed(1)}× avg</span></div>}
                  </div>
                </div>
              )}
              {!selectedPick && selectedMomentum && (
                <div className="px-4 py-3 border-b border-[var(--border)] text-body">
                  <div className="text-label uppercase tracking-[0.16em] text-bull">
                    Weekly momentum · {selectedMomentum.status === 'NEW' ? 'new buy' : selectedMomentum.status === 'EXIT' ? 'sell at the next open' : 'holding'}
                  </div>
                  <div className="mt-1 text-[var(--text-muted)]">
                    Weekly RSI(14) {selectedMomentum.rsi_prev.toFixed(1)} → {selectedMomentum.rsi.toFixed(1)}.
                    {selectedMomentum.status === 'NEW' && ' It closed the week above 70: buy at the next open.'}
                    {selectedMomentum.status === 'EXIT' && ' The weekly RSI closed under 65: sell at the next open.'}
                    {selectedMomentum.status === 'HOLD' && ' Still above the 65 exit line; check again at the next weekly close.'}
                    {selectedMomentum.list_rank != null && ` #${selectedMomentum.list_rank} on this month's momentum list.`}
                    {selectedMomentum.entry != null && selectedMomentum.entry_date && selectedMomentum.gain_pct != null &&
                      ` Entered ${fmtDay(selectedMomentum.entry_date)} at ${fmtPx(selectedMomentum.entry)}: ${selectedMomentum.gain_pct >= 0 ? '+' : ''}${selectedMomentum.gain_pct.toFixed(1)}% so far.`}
                  </div>
                </div>
              )}
              {!selectedPick && !selectedMomentum && selectedTurn && (
                <div className="px-4 py-3 border-b border-[var(--border)] text-body">
                  <div className="text-label uppercase tracking-[0.16em] text-[#f59e0b]">Turnaround watch</div>
                  <div className="mt-1 text-[var(--text-muted)]">
                    Closed back above its 200 EMA on {fmtDay(selectedTurn.signal_date)} at {fmtPx(selectedTurn.signal_close)}, after most of the last 6 months below it and a {selectedTurn.fall_pct.toFixed(0)}% fall from its 1-year high.
                    {' '}Now {selectedTurn.since_signal_pct >= 0 ? '+' : ''}{selectedTurn.since_signal_pct.toFixed(1)}% since, {selectedTurn.off_low_pct.toFixed(0)}% above its low.
                    {selectedTurn.list_rank != null && ` Momentum rank #${selectedTurn.list_rank} (buys need the top 60).`}
                    {' '}If you act on it: small size, stop under the 20-day low ({fmtPx(selectedTurn.stop)}). A research shortlist, not a tested buy.
                  </div>
                </div>
              )}
              {!selectedPick && selectedFollower && (
                <div className="px-4 py-3 border-b border-[var(--border)] text-body">
                  <div className="text-label uppercase tracking-[0.16em] text-[#3b82f6]">21 EMA follower</div>
                  <div className="mt-1 text-[var(--text-muted)]">
                    Over the last year its pullbacks to the 21 EMA held {Math.round(selectedFollower.respect * 100)}% of the time ({selectedFollower.touches} pullbacks).
                    {selectedFollower.at_ema_today ? ' It is at the 21 EMA today.' : ` It is ${selectedFollower.dist_pct.toFixed(1)}% above it now.`}
                    {' '}Exit on a close below {fmtPx(selectedFollower.exit_below)} (0.5 ATR under the EMA). Trend-follow watch, not a tested buy.
                  </div>
                </div>
              )}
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
