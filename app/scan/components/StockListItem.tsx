'use client'

import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { StarIcon } from '@heroicons/react/24/solid'
import { StarIcon as StarOutline } from '@heroicons/react/24/outline'
import AnimatedNumber from '../../components/AnimatedNumber'
import FadeIn from '../../components/FadeIn'

export interface StockRow {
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
  meta?: {
    fno_state?: 'READY' | 'WATCH' | 'EXTENDED' | 'BROKEN' | null
    ema_period?: number | null
    stage2?: boolean
    stage2_weeks?: number
    days_above_ema?: number | null
    weeks_above_ema?: number | null
    distance_pct?: number | null
    entry_price?: number | null
    stop_loss?: number | null
    ready?: boolean
  }
}

const BORDER_COLOR: Record<string, string> = {
  BREAKOUT: 'border-bull', RETEST: 'border-bull',
  WATCH: 'border-[var(--text-muted)]', BREAKDOWN: 'border-bear',
}
const STATUS_COLOR: Record<string, string> = {
  BREAKOUT: 'text-bull', RETEST: 'text-bull',
  WATCH: 'text-[var(--text-muted)]', BREAKDOWN: 'text-bear',
}

export function StockListItem({ stock, selected, onSelect, watched, onToggleWatch, resultDays, variant = 'default' }: {
  stock: StockRow
  selected: boolean
  onSelect: (s: string) => void
  watched: boolean
  onToggleWatch: (s: string) => void
  resultDays?: number
  variant?: 'default' | 'derivatives'
}) {
  const prevPrice = useRef(stock.price)
  const [tick, setTick] = useState('')

  useEffect(() => {
    if (prevPrice.current != null && stock.price != null && stock.price !== prevPrice.current) {
      setTick(stock.price > prevPrice.current ? 'tick-up' : 'tick-down')
      const t = setTimeout(() => setTick(''), 800)
      prevPrice.current = stock.price
      return () => clearTimeout(t)
    }
    prevPrice.current = stock.price
  }, [stock.price])

  const fnoState = stock.meta?.fno_state || null
  const borderColor = variant === 'derivatives'
    ? (fnoState === 'READY' ? 'border-bull' :
      fnoState === 'WATCH' ? 'border-blue-400' :
      fnoState === 'EXTENDED' ? 'border-yellow-400' :
      fnoState === 'BROKEN' ? 'border-bear' :
      'border-transparent')
    : (BORDER_COLOR[stock.status || ''] || 'border-transparent')
  const statusColor = variant === 'derivatives'
    ? (fnoState === 'READY' ? 'text-bull' :
      fnoState === 'WATCH' ? 'text-blue-400' :
      fnoState === 'EXTENDED' ? 'text-yellow-400' :
      fnoState === 'BROKEN' ? 'text-bear' :
      'text-[var(--text-muted)]')
    : (STATUS_COLOR[stock.status || ''] || 'text-[var(--text-muted)]')

  const surferSetup = stock.meta?.ema_period
    ? `${stock.meta.ema_period} EMA ${
        stock.surfer_status === 'ENTRY' ? 'retest' :
        stock.surfer_status === 'NEAR_EMA' ? 'rebound' :
        stock.surfer_status === 'SURFING' ? 'support' :
        stock.surfer_status === 'EXIT' ? 'break' :
        'setup'
      }`
    : null

  const derivativesSummary = [
    surferSetup || (stock.status === 'BREAKOUT' ? 'Breakout setup' : null),
    stock.meta?.stage2_weeks ? `Stage 2 ${stock.meta.stage2_weeks}w` : null,
    stock.meta?.days_above_ema ? `Above EMA ${stock.meta.days_above_ema}d` : null,
  ].filter(Boolean).join(' • ')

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
        <div className="flex items-center gap-1.5">
          <span className="text-body font-medium truncate">{stock.symbol}</span>
          {variant !== 'derivatives' && stock.meta?.ema_period ? (
            <span className="text-label px-1 rounded bg-[var(--surface-light)] text-[var(--text-muted)] flex-shrink-0">
              {stock.meta.ema_period} EMA
            </span>
          ) : null}
          {variant !== 'derivatives' && stock.meta?.stage2 ? (
            <span className="text-label px-1 rounded bg-bull/15 text-bull font-bold flex-shrink-0">
              S2
            </span>
          ) : null}
          {resultDays != null && resultDays <= 3 && (
            <span className="text-label px-1 rounded bg-yellow-400/15 text-yellow-400 font-bold flex-shrink-0">
              RES{resultDays > 0 ? ` ${resultDays}d` : ''}
            </span>
          )}
        </div>
        {variant === 'derivatives' && derivativesSummary && (
          <div className="mt-0.5 text-label text-[var(--text-muted)] truncate">{derivativesSummary}</div>
        )}
      </div>

      <div className="text-right flex-shrink-0">
        <AnimatedNumber value={stock.price} className="text-body font-mono"
          format={n => `₹${Math.round(n).toLocaleString('en-IN')}`} />
        <div className="flex items-center justify-end gap-1.5">
          {stock.change_pct !== null && (
            <AnimatedNumber value={stock.change_pct}
              className={`text-label font-mono ${stock.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}
              format={n => `${n >= 0 ? '+' : ''}${n.toFixed(1)}%`} />
          )}
          {stock.status && variant !== 'derivatives' && <span className={`text-label font-semibold ${statusColor}`}>{stock.status}</span>}
        </div>
        {variant !== 'derivatives' && (stock.meta?.distance_pct != null || stock.meta?.entry_price != null || stock.meta?.stop_loss != null) && (
          <div className="flex items-center justify-end gap-1.5 text-label text-[var(--text-muted)] mt-0.5">
            {stock.meta?.distance_pct != null ? <span>{stock.meta.distance_pct > 0 ? '+' : ''}{stock.meta.distance_pct.toFixed(1)}%</span> : null}
            {stock.meta?.entry_price != null ? <span>E ₹{Math.round(stock.meta.entry_price)}</span> : null}
            {stock.meta?.stop_loss != null ? <span>SL ₹{Math.round(stock.meta.stop_loss)}</span> : null}
          </div>
        )}
        {variant === 'derivatives' && (
          <div className={`mt-0.5 text-label font-medium ${statusColor}`}>
            {fnoState === 'READY' ? 'Ready now' :
             fnoState === 'WATCH' ? 'On watch' :
             fnoState === 'EXTENDED' ? 'Extended' :
             fnoState === 'BROKEN' ? 'Broken' :
             stock.surfer_status?.replace(/_/g, ' ') || 'F&O'}
          </div>
        )}
      </div>
    </div>
  )
}

export function SectionHeader({ section, count }: { section: string; count: number }) {
  return (
    <div className="sticky top-0 z-10 px-3 py-1.5 text-label font-semibold uppercase tracking-wide text-[var(--text-muted)] bg-[var(--bg)]/95 backdrop-blur-sm border-b border-[var(--border)]">
      {section} <span className="opacity-50">({count})</span>
    </div>
  )
}

export function StockInfoBar({ stock, signals, cdnResults, watchlist, onToggleWatch }: {
  stock: StockRow
  signals: any[]
  cdnResults: Map<string, { meeting_date: string; days: number }>
  watchlist: { has: (s: string) => boolean; toggle: (s: string) => void }
  onToggleWatch: (s: string) => void
}) {
  return (
    <div className="border-t border-[var(--border)] bg-[var(--surface)]">
      <div className="flex items-center gap-2 px-3 py-2">
        <button onClick={() => onToggleWatch(stock.symbol)} className="text-yellow-500/40 hover:text-yellow-500 transition flex-shrink-0">
          {watchlist.has(stock.symbol) ? <StarIcon className="w-3.5 h-3.5 text-yellow-500" /> : <StarOutline className="w-3.5 h-3.5" />}
        </button>
        <span className="font-semibold text-body">{stock.symbol}</span>
        {stock.price && (
          <AnimatedNumber value={stock.price} className="font-mono text-body"
            format={n => `₹${n.toLocaleString('en-IN', { minimumFractionDigits: 1 })}`} />
        )}
        {stock.change_pct !== null && (
          <AnimatedNumber value={stock.change_pct}
            className={`font-mono text-body ${stock.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}
            format={n => `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`} />
        )}
        {stock.signal && (
          <span className={`ml-auto px-1.5 py-0.5 rounded text-label font-bold ${
            stock.signal === 'BUY' ? 'bg-bull/20 text-bull' : 'bg-bear/20 text-bear'
          }`}>{stock.signal === 'BUY' ? 'Bullish' : 'Bearish'}</span>
        )}
        {(() => {
          const rd = cdnResults.get(stock.symbol)
          return rd ? (
            <Link href="/results" className="px-1.5 py-0.5 rounded text-label font-bold bg-yellow-400/15 text-yellow-400 hover:bg-yellow-400/25 transition">
              Results {rd.days === 0 ? 'today' : rd.days === 1 ? 'tomorrow' : `in ${rd.days}d`}
            </Link>
          ) : null
        })()}
      </div>

      <details className="group" open>
        <summary className="flex items-center gap-2 px-3 py-1 cursor-pointer text-label text-[var(--text-muted)] hover:text-[var(--text)] border-t border-[var(--border)]/50">
          <span>Details</span>
          {stock.status && (
            <span className={`text-label font-bold ${
              stock.status === 'BREAKOUT' || stock.status === 'RETEST' ? 'text-bull' :
              stock.status === 'BREAKDOWN' ? 'text-bear' : 'text-[var(--text-muted)]'
            }`}>{stock.status}</span>
          )}
          {stock.surfer_status && (
            <span className={`text-label font-bold ${
              stock.surfer_status === 'ENTRY' ? 'text-bull' :
              stock.surfer_status === 'EXIT' ? 'text-bear' : 'text-[var(--text-muted)]'
            }`}>{
              stock.surfer_status === 'SURFING' ? 'Surfing' :
              stock.surfer_status === 'ENTRY' ? 'EMA Retest' :
              stock.surfer_status === 'EXIT' ? 'EMA Break' :
              stock.surfer_status === 'NEAR_EMA' ? 'Near EMA' :
              stock.surfer_status
            }</span>
          )}
          <span className="ml-auto group-open:rotate-180 transition">▾</span>
        </summary>
        <div className="grid grid-cols-3 gap-x-3 gap-y-1.5 px-3 py-2 text-body">
          {stock.market_cap != null && <div><span className="text-[var(--text-muted)]">MCap</span><br /><span className="font-mono">₹{(stock.market_cap / 10000000).toFixed(0)} Cr</span></div>}
          {stock.pe_ratio != null && <div><span className="text-[var(--text-muted)]">PE</span><br /><span className="font-mono">{stock.pe_ratio}</span></div>}
          {stock.fundamental_score != null && stock.fundamental_score > 0 && <div><span className="text-[var(--text-muted)]">F-Score</span><br /><span className={`font-mono font-bold ${stock.fundamental_score >= 4 ? 'text-bull' : ''}`}>{stock.fundamental_score}</span></div>}
          {stock.score != null && <div><span className="text-[var(--text-muted)]">Confidence</span><br /><span className="font-mono">{(stock.score * 100).toFixed(0)}%</span></div>}
        </div>
      </details>
    </div>
  )
}
