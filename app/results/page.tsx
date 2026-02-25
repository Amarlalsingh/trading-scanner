'use client'

import { useState, useEffect } from 'react'
import { fetchCDN } from '../lib/cdn'
import { supabase } from '../lib/supabase'
import Link from 'next/link'

interface ResultEntry { symbol: string; company: string; meeting_date: string }
interface Reaction { date: string; change_pct: number; vol_ratio: number }
interface ResultHistory { reactions: Reaction[]; avg_move: number; bias: string; up_ratio: string; quarterly: any }
interface ConcallQuarter { quarter: string; guidance: { metric: string; target: string; timeframe: string }[]; actuals: { metric: string; value: string; yoy_change: string }[]; highlights: string[]; risks: string[]; tone: string }

export default function Results() {
  const [results, setResults] = useState<ResultEntry[]>([])
  const [history, setHistory] = useState<Record<string, ResultHistory>>({})
  const [concalls, setConcalls] = useState<Record<string, ConcallQuarter[]>>({})
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    Promise.all([
      fetchCDN<ResultEntry[]>('api/results.json')
        .catch(() => supabase.from('result_calendar').select('*').order('meeting_date').then(r => r.data || [])),
      fetchCDN<Record<string, ResultHistory>>('api/result_history.json').catch(() => ({})),
      fetchCDN<Record<string, ConcallQuarter[]>>('api/concall_guidance.json').catch(() => ({})),
    ]).then(([cal, hist, cc]) => {
      setResults(cal)
      setHistory(hist)
      setConcalls(cc)
      setLoading(false)
    })
  }, [])

  const today = new Date().toISOString().slice(0, 10)
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10)
  const parseDate = (d: string) => { try { return new Date(d).toISOString().slice(0, 10) } catch { return d } }

  const todayResults = results.filter(r => parseDate(r.meeting_date) === today)
  const tomorrowResults = results.filter(r => parseDate(r.meeting_date) === tomorrow)
  const upcomingResults = results.filter(r => parseDate(r.meeting_date) > tomorrow)
    .sort((a, b) => parseDate(a.meeting_date).localeCompare(parseDate(b.meeting_date)))

  const upcomingByDate: Record<string, ResultEntry[]> = {}
  upcomingResults.forEach(r => { const d = parseDate(r.meeting_date); (upcomingByDate[d] ||= []).push(r) })

  if (loading) return <div className="flex items-center justify-center h-[80vh] text-[var(--text-muted)]">Loading...</div>

  return (
    <div className="max-w-2xl mx-auto px-4 py-5 h-[calc(100vh-48px)] overflow-y-auto">
      <div className="flex items-center gap-4 mb-5">
        <h1 className="text-lg font-semibold tracking-tight">Results Calendar</h1>
        <div className="flex-1" />
        <span className="text-[10px] text-[var(--text-muted)]">{results.length} upcoming</span>
      </div>

      {results.length === 0 ? (
        <div className="text-center py-16 text-[var(--text-muted)]">
          <p className="text-sm mb-1">No upcoming results for watchlist stocks</p>
          <p className="text-[11px] opacity-60">Fetched from BSE corporate filings</p>
        </div>
      ) : (
        <div className="space-y-4">
          {todayResults.length > 0 && <Section label="Today" dot="bg-bear" results={todayResults} history={history} concalls={concalls} />}
          {tomorrowResults.length > 0 && <Section label="Tomorrow" dot="bg-yellow-400" results={tomorrowResults} history={history} concalls={concalls} />}
          {Object.entries(upcomingByDate).map(([date, entries]) => {
            const d = new Date(date)
            const label = d.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })
            return <Section key={date} label={label} results={entries} history={history} concalls={concalls} />
          })}
        </div>
      )}
    </div>
  )
}

function Section({ label, dot, results, history, concalls }: {
  label: string; dot?: string; results: ResultEntry[]; history: Record<string, ResultHistory>; concalls: Record<string, ConcallQuarter[]>
}) {
  return (
    <div>
      <div className="flex items-center gap-2 mb-2 px-1">
        {dot && <div className={`w-1.5 h-1.5 rounded-full ${dot}`} />}
        <span className="text-xs font-semibold uppercase tracking-wide text-[var(--text-muted)]">{label}</span>
        <span className="text-[10px] text-[var(--text-muted)] opacity-50">{results.length}</span>
      </div>
      <div className="space-y-2">
        {results.map((r, i) => <ResultCard key={i} entry={r} hist={history[r.symbol]} concall={concalls[r.symbol]} />)}
      </div>
    </div>
  )
}

function ResultCard({ entry, hist, concall }: { entry: ResultEntry; hist?: ResultHistory; concall?: ConcallQuarter[] }) {
  const [expanded, setExpanded] = useState(false)
  const latest = concall?.[0]

  return (
    <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] overflow-hidden">
      <div className="flex items-center gap-3 p-3 cursor-pointer hover:bg-[var(--surface-light)] transition"
        onClick={() => setExpanded(!expanded)}>
        <Link href={`/?symbol=${entry.symbol}`} onClick={e => e.stopPropagation()}
          className="text-sm font-medium min-w-[80px] hover:text-accent transition">{entry.symbol}</Link>
        <span className="text-[11px] text-[var(--text-muted)] flex-1 truncate">{entry.company}</span>

        {/* Mini reaction badges */}
        {hist?.reactions && hist.reactions.length > 0 && (
          <div className="flex items-center gap-1">
            {hist.reactions.slice(0, 4).map((r, i) => (
              <span key={i} className={`text-[9px] font-mono px-1 py-0.5 rounded ${
                r.change_pct >= 0 ? 'bg-bull/10 text-bull' : 'bg-bear/10 text-bear'
              }`}>{r.change_pct >= 0 ? '+' : ''}{r.change_pct}%</span>
            ))}
          </div>
        )}

        <span className={`text-[var(--text-muted)] text-xs transition ${expanded ? 'rotate-180' : ''}`}>▼</span>
      </div>

      {expanded && hist && (
        <div className="px-3 pb-3 pt-1 border-t border-[var(--border)] space-y-3">
          {/* Result day history */}
          {hist.reactions?.length > 0 && (
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-2">Result Day History</div>
              <div className="space-y-1">
                {hist.reactions.map((r, i) => (
                  <div key={i} className="flex items-center gap-2 text-xs">
                    <span className="text-[var(--text-muted)] font-mono w-[75px]">{r.date}</span>
                    <div className="flex-1 h-1.5 bg-[var(--surface-light)] rounded-full overflow-hidden">
                      <div className={`h-full rounded-full ${r.change_pct >= 0 ? 'bg-bull/50' : 'bg-bear/50'}`}
                        style={{ width: `${Math.min(Math.abs(r.change_pct) / (hist.avg_move * 2) * 100, 100)}%`, marginLeft: r.change_pct < 0 ? 'auto' : undefined }} />
                    </div>
                    <span className={`font-mono w-[45px] text-right ${r.change_pct >= 0 ? 'text-bull' : 'text-bear'}`}>
                      {r.change_pct >= 0 ? '+' : ''}{r.change_pct}%
                    </span>
                    {r.vol_ratio > 1.5 && <span className="text-[9px] text-[var(--text-muted)]">{r.vol_ratio}x vol</span>}
                  </div>
                ))}
              </div>
              <div className="flex items-center gap-3 mt-2 text-[10px]">
                <span className="text-[var(--text-muted)]">Avg move: <span className="font-mono font-semibold text-[var(--text)]">±{hist.avg_move}%</span></span>
                <span className="text-[var(--text-muted)]">Bias: <span className={`font-semibold ${hist.bias === 'bullish' ? 'text-bull' : hist.bias === 'bearish' ? 'text-bear' : 'text-[var(--text)]'}`}>{hist.bias} ({hist.up_ratio})</span></span>
              </div>
            </div>
          )}

          {/* Quarterly trend */}
          {hist.quarterly && (
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-2">Quarterly Trend</div>
              <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs">
                {hist.quarterly.sales_growth_ttm != null && (
                  <div className="flex justify-between">
                    <span className="text-[var(--text-muted)]">Revenue TTM</span>
                    <span className={`font-mono ${hist.quarterly.sales_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{hist.quarterly.sales_growth_ttm}%</span>
                  </div>
                )}
                {hist.quarterly.profit_growth_ttm != null && (
                  <div className="flex justify-between">
                    <span className="text-[var(--text-muted)]">Profit TTM</span>
                    <span className={`font-mono ${hist.quarterly.profit_growth_ttm > 0 ? 'text-bull' : 'text-bear'}`}>{hist.quarterly.profit_growth_ttm}%</span>
                  </div>
                )}
                {hist.quarterly.sales_qoq_growth != null && (
                  <div className="flex justify-between">
                    <span className="text-[var(--text-muted)]">Revenue QoQ</span>
                    <span className={`font-mono ${hist.quarterly.sales_qoq_growth > 0 ? 'text-bull' : 'text-bear'}`}>{hist.quarterly.sales_qoq_growth}%</span>
                  </div>
                )}
                {hist.quarterly.profit_qoq_growth != null && (
                  <div className="flex justify-between">
                    <span className="text-[var(--text-muted)]">Profit QoQ</span>
                    <span className={`font-mono ${hist.quarterly.profit_qoq_growth > 0 ? 'text-bull' : 'text-bear'}`}>{hist.quarterly.profit_qoq_growth}%</span>
                  </div>
                )}
                {hist.quarterly.opm_latest != null && (
                  <div className="flex justify-between">
                    <span className="text-[var(--text-muted)]">OPM</span>
                    <span className="font-mono">{hist.quarterly.opm_latest}%{hist.quarterly.opm_expanding ? ' ↑' : ''}</span>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Concall Guidance */}
          {latest && (
            <div>
              <div className="flex items-center gap-2 mb-2">
                <span className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">Concall — {latest.quarter}</span>
                <span className={`text-[9px] px-1.5 py-0.5 rounded font-medium ${
                  latest.tone === 'confident' ? 'bg-bull/10 text-bull' : latest.tone === 'cautious' ? 'bg-bear/10 text-bear' : 'bg-[var(--surface-light)] text-[var(--text-muted)]'
                }`}>{latest.tone}</span>
              </div>
              {latest.guidance.length > 0 && (
                <div className="mb-2">
                  <div className="text-[9px] text-[var(--text-muted)] mb-1">Forward Guidance</div>
                  {latest.guidance.map((g, i) => (
                    <div key={i} className="text-xs flex gap-2 py-0.5">
                      <span className="text-[var(--text-muted)] min-w-[100px]">{g.metric}</span>
                      <span className="font-mono">{g.target}</span>
                      {g.timeframe && <span className="text-[var(--text-muted)] text-[10px]">({g.timeframe})</span>}
                    </div>
                  ))}
                </div>
              )}
              {latest.highlights.length > 0 && (
                <div className="mb-2">
                  <div className="text-[9px] text-[var(--text-muted)] mb-1">Key Highlights</div>
                  {latest.highlights.map((h, i) => (
                    <div key={i} className="text-[11px] text-[var(--text-muted)] py-0.5">• {h}</div>
                  ))}
                </div>
              )}
              {latest.risks.length > 0 && (
                <div>
                  <div className="text-[9px] text-[var(--text-muted)] mb-1">Risks Mentioned</div>
                  {latest.risks.map((r, i) => (
                    <div key={i} className="text-[11px] text-bear/70 py-0.5">⚠ {r}</div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {expanded && !hist && (
        <div className="px-3 pb-3 pt-1 border-t border-[var(--border)] text-[11px] text-[var(--text-muted)]">
          History populates after next morning refresh
        </div>
      )}
    </div>
  )
}
