'use client'

import { useState, useEffect } from 'react'
import { fetchCDN } from '../lib/cdn'
import Link from 'next/link'
import FadeIn from '../components/FadeIn'

interface Summary {
  total_signals: number; closed: number; open: number
  wins: number; losses: number; expired: number
  win_rate: number; avg_return: number; avg_win: number; avg_loss: number
}
interface PatternStat { total: number; wins: number; losses: number; expired: number; win_rate: number; avg_return: number }
interface Signal {
  symbol: string; pattern: string; signal_type: string; detected_on: string
  buy_price: number | null; stop_loss: number | null; target_price: number | null
  risk_reward: number | null; confidence: number | null; status: string | null
  outcome: string; actual_return_pct: number | null; outcome_date: string | null
}
interface TrackRecord { summary: Summary; by_pattern: Record<string, PatternStat>; signals: Signal[] }

const OUTCOME_BADGE: Record<string, { label: string; color: string }> = {
  'TARGET_HIT': { label: '✓ Target', color: 'bg-bull/15 text-bull' },
  'STOPPED_OUT': { label: '✗ SL Hit', color: 'bg-bear/15 text-bear' },
  'EXPIRED': { label: '⏳ Expired', color: 'bg-[var(--surface-light)] text-[var(--text-muted)]' },
  'OPEN': { label: '● Active', color: 'bg-accent/15 text-accent' },
}

function StatCard({ label, value, sub, color }: { label: string; value: string; sub?: string; color?: string }) {
  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3 text-center">
      <div className={`text-xl font-bold font-mono ${color || ''}`}>{value}</div>
      <div className="text-label text-[var(--text-muted)]">{label}</div>
      {sub && <div className="text-label text-[var(--text-muted)] opacity-60">{sub}</div>}
    </div>
  )
}

export default function TrackRecordPage() {
  const [data, setData] = useState<TrackRecord | null>(null)
  const [loading, setLoading] = useState(true)
  const [filter, setFilter] = useState<'all' | 'TARGET_HIT' | 'STOPPED_OUT' | 'OPEN'>('all')
  const [patternFilter, setPatternFilter] = useState<string>('all')
  const [dateFilter, setDateFilter] = useState<'all' | '30d' | '90d' | '1y'>('all')
  const [visibleCount, setVisibleCount] = useState(50)
  const [sortBy, setSortBy] = useState<'outcome_date' | 'detected_on' | 'return'>('outcome_date')

  useEffect(() => {
    fetchCDN<TrackRecord>('api/track_record.json')
      .then(setData)
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [])

  const [symbolSearch, setSymbolSearch] = useState('')

  if (loading) return (
    <div className="flex items-center justify-center h-[80vh]">
      <div className="w-full max-w-md px-8 space-y-3">
        {Array.from({ length: 4 }).map((_, i) => (
          <div key={i} className="animate-pulse rounded-xl border border-[var(--border)] p-4 space-y-2">
            <div className="h-6 w-20 bg-[var(--surface-light)] rounded" />
            <div className="h-3 w-full bg-[var(--surface-light)] rounded" />
          </div>
        ))}
      </div>
    </div>
  )

  if (!data || !data.summary.total_signals) return (
    <div className="flex items-center justify-center h-[80vh] text-[var(--text-muted)]">
      <div className="text-center">
        <p className="text-title mb-2">No track record data yet</p>
        <p className="text-body opacity-60">Signal outcomes are computed daily after market close</p>
      </div>
    </div>
  )

  const s = data.summary
  const patterns = Object.entries(data.by_pattern).sort((a, b) => b[1].total - a[1].total)

  const normalizePattern = (p: string) => p.endsWith(' (W)') ? p.slice(0, -4) : p

  const getDateFilterRange = (filter: string): number | null => {
    const now = new Date()
    switch (filter) {
      case '30d': return 30
      case '90d': return 90
      case '1y': return 365
      default: return null
    }
  }

  const filtered = data.signals
    .filter(sig => {
      if (filter !== 'all' && sig.outcome !== filter) return false
      if (patternFilter !== 'all' && normalizePattern(sig.pattern) !== patternFilter) return false
      if (symbolSearch && !sig.symbol.toLowerCase().includes(symbolSearch.toLowerCase())) return false
      
      // Apply date filter
      if (dateFilter !== 'all') {
        const daysAgo = getDateFilterRange(dateFilter)
        if (daysAgo) {
          const signalDate = new Date(sig.detected_on)
          const cutoffDate = new Date()
          cutoffDate.setDate(cutoffDate.getDate() - daysAgo)
          if (signalDate < cutoffDate) return false
        }
      }
      return true
    })
    .sort((a, b) => {
      if (sortBy === 'return') {
        // Closed signals by return desc, open at bottom
        if (a.actual_return_pct == null && b.actual_return_pct == null) return 0
        if (a.actual_return_pct == null) return 1
        if (b.actual_return_pct == null) return -1
        return b.actual_return_pct - a.actual_return_pct
      }
      if (sortBy === 'outcome_date') {
        // Closed signals by outcome date desc, open at bottom
        if (!a.outcome_date && !b.outcome_date) return b.detected_on.localeCompare(a.detected_on)
        if (!a.outcome_date) return 1
        if (!b.outcome_date) return -1
        return b.outcome_date.localeCompare(a.outcome_date)
      }
      return b.detected_on.localeCompare(a.detected_on)
    })

  const visible = filtered.slice(0, visibleCount)

  return (
    <div className="w-full h-[calc(100vh-48px)] overflow-y-auto scrollbar-hide"><div className="max-w-4xl mx-auto px-4 py-10">
      <div className="flex items-center gap-3 mb-5">
        <h1 className="text-lg font-semibold tracking-tight">Track Record</h1>
        <span className="text-label text-[var(--text-muted)]">{s.total_signals} signals · {s.closed} closed</span>
      </div>

      {/* Hero stats */}
      <FadeIn>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 mb-5">
          <StatCard label="Avg Return / Signal" value={`${s.avg_return >= 0 ? '+' : ''}${s.avg_return}%`}
            color={s.avg_return >= 0 ? 'text-bull' : 'text-bear'} />
          <StatCard label="Targets Hit" value={`${s.wins}`}
            sub={`of ${s.closed} closed`} color="text-bull" />
          <StatCard label="Avg Win" value={`+${Math.max(s.avg_win, 0)}%`} color="text-bull" />
          <StatCard label="Avg Loss" value={`${s.avg_loss}%`} color="text-bear" />
        </div>
      </FadeIn>

      {/* Win/Loss bar */}
      <FadeIn delay={50}>
        <div className="mb-5">
          <div className="flex items-center gap-2 mb-1">
            <span className="text-label text-bull">{s.wins} wins</span>
            <div className="flex-1" />
            <span className="text-label text-bear">{s.losses} losses</span>
            <span className="text-label text-[var(--text-muted)]">{s.expired} expired</span>
          </div>
          <div className="h-2.5 bg-[var(--surface-light)] rounded-full overflow-hidden flex">
            {s.closed > 0 && <>
              <div className="h-full bg-bull/70" style={{ width: `${s.wins / s.closed * 100}%` }} />
              <div className="h-full bg-bear/70" style={{ width: `${s.losses / s.closed * 100}%` }} />
            </>}
          </div>
          {s.open > 0 && <div className="text-label text-[var(--text-muted)] mt-1">{s.open} signals still active</div>}
        </div>
      </FadeIn>

      {/* Pattern breakdown */}
      {patterns.length > 0 && (
        <FadeIn delay={100}>
          <div className="mb-5">
            <div className="text-body font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-2">By Pattern</div>
            <div className="space-y-1">
              {patterns.map(([name, p]) => (
                <button key={name} onClick={() => setPatternFilter(patternFilter === name ? 'all' : name)}
                  className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg transition text-left ${
                    patternFilter === name ? 'bg-accent/10 border border-accent/20' : 'hover:bg-[var(--surface-light)] border border-transparent'
                  }`}>
                  <span className="text-body font-medium flex-1">{name}</span>
                  <span className="text-label text-[var(--text-muted)]">{p.total} signals</span>
                  <span className={`text-label font-mono font-bold ${p.avg_return >= 0 ? 'text-bull' : 'text-bear'}`}>{p.avg_return >= 0 ? '+' : ''}{p.avg_return}% avg</span>
                </button>
              ))}
            </div>
          </div>
        </FadeIn>
      )}

      {/* Filters */}
      <div className="flex items-center gap-2 mb-3 flex-wrap">
        <input value={symbolSearch} onChange={e => { setSymbolSearch(e.target.value); setVisibleCount(50) }}
          placeholder="Search symbol..."
          className="px-2.5 py-1 rounded-lg text-label border border-[var(--border)] bg-[var(--surface)] focus:outline-none focus:border-accent w-32" />
        {(['all', 'OPEN', 'TARGET_HIT', 'STOPPED_OUT'] as const).map(f => (
          <button key={f} onClick={() => { setFilter(f); setVisibleCount(50) }}
            className={`px-2.5 py-1 rounded-lg text-label font-medium transition border ${
              filter === f ? 'border-accent/30 bg-accent/10 text-[var(--text)]' : 'border-[var(--border)] text-[var(--text-muted)]'
            }`}>{f === 'all' ? `All (${data.signals.length})` : `${OUTCOME_BADGE[f].label} (${data.signals.filter(s => s.outcome === f).length})`}</button>
        ))}
        {/* Date filters */}
        {(['all', '30d', '90d', '1y'] as const).map(f => (
          <button key={f} onClick={() => { setDateFilter(f); setVisibleCount(50) }}
            className={`px-2.5 py-1 rounded-lg text-label font-medium transition border ${
              dateFilter === f ? 'border-accent/30 bg-accent/10 text-[var(--text)]' : 'border-[var(--border)] text-[var(--text-muted)]'
            }`}>
            {f === 'all' ? 'All time' : f === '30d' ? 'Last 30d' : f === '90d' ? 'Last 90d' : 'Last year'}
          </button>
        ))}
        {patternFilter !== 'all' && (
          <button onClick={() => setPatternFilter('all')}
            className="px-2.5 py-1 rounded-lg text-label font-medium border border-accent/30 bg-accent/10 text-[var(--text)] flex items-center gap-1">
            {patternFilter} <span className="text-[var(--text-muted)]">×</span>
          </button>
        )}
      </div>

      {/* Signal list */}
      <div className="flex items-center gap-2 mb-2">
        <span className="text-label text-[var(--text-muted)] flex-1">{filtered.length} signals</span>
        <select value={sortBy} onChange={e => { setSortBy(e.target.value as typeof sortBy); setVisibleCount(50) }}
          className="px-2 py-1 rounded-lg text-label border border-[var(--border)] bg-[var(--surface)] focus:outline-none focus:border-accent">
          <option value="outcome_date">Sort: Recent outcome</option>
          <option value="detected_on">Sort: Detected date</option>
          <option value="return">Sort: Best return</option>
        </select>
      </div>
      <div className="space-y-1.5">
        {visible.map((sig, i) => {
          const badge = OUTCOME_BADGE[sig.outcome] || OUTCOME_BADGE['OPEN']
          const daysAgo = Math.round((Date.now() - new Date(sig.detected_on).getTime()) / 86400000)
          return (
            <FadeIn key={`${sig.symbol}-${sig.pattern}-${sig.detected_on}`} delay={Math.min(i * 20, 200)}>
              <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
                <div className="flex items-center gap-2 flex-wrap">
                  <Link href={`/scan?symbol=${sig.symbol}`} className="text-body font-semibold hover:text-accent transition">{sig.symbol}</Link>
                  <span className={`px-1.5 py-0.5 rounded text-label font-bold ${
                    sig.signal_type === 'BUY' ? 'bg-bull/15 text-bull' : 'bg-bear/15 text-bear'
                  }`}>{sig.signal_type === 'BUY' ? 'Bullish' : 'Bearish'}</span>
                  <span className="text-label text-[var(--text-muted)]">{sig.pattern}</span>
                  <div className="flex-1" />
                  <span className={`px-1.5 py-0.5 rounded text-label font-bold ${badge.color}`}>{badge.label}</span>
                </div>
                <div className="flex items-center gap-3 mt-1.5 text-label text-[var(--text-muted)] flex-wrap">
                  {sig.buy_price && <span>Entry ₹{sig.buy_price}</span>}
                  {sig.target_price && <span>Target ₹{sig.target_price}</span>}
                  {sig.stop_loss && <span>SL ₹{sig.stop_loss}</span>}
                  {sig.risk_reward && <span>R:R {sig.risk_reward}</span>}
                  <span>{daysAgo === 0 ? 'Today' : daysAgo === 1 ? 'Yesterday' : `${daysAgo}d ago`}</span>
                  {sig.actual_return_pct != null && (
                    <span className={`font-mono font-bold ${sig.actual_return_pct >= 0 ? 'text-bull' : 'text-bear'}`}>
                      {sig.actual_return_pct >= 0 ? '+' : ''}{sig.actual_return_pct}%
                    </span>
                  )}
                </div>
              </div>
            </FadeIn>
          )
        })}
        {filtered.length === 0 && (
          <div className="text-center py-12 text-[var(--text-muted)] text-body">No signals match this filter</div>
        )}
        {visibleCount < filtered.length && (
          <button onClick={() => setVisibleCount(v => v + 50)}
            className="w-full py-2 text-label text-[var(--text-muted)] border border-[var(--border)] rounded-xl hover:border-accent/30 hover:text-[var(--text)] transition">
            Load more ({filtered.length - visibleCount} remaining)
          </button>
        )}
      </div>
    </div>
    </div>
  )
}