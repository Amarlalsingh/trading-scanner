'use client'

import { useState, useEffect } from 'react'
import { fetchCDN } from '../lib/cdn'
import { supabase } from '../lib/supabase'
import Link from 'next/link'

interface ResultEntry { symbol: string; company: string; meeting_date: string }

export default function Results() {
  const [results, setResults] = useState<ResultEntry[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    fetchCDN<ResultEntry[]>('api/results.json')
      .catch(() => supabase.from('result_calendar').select('*').order('meeting_date').then(r => r.data || []))
      .then(data => { setResults(data); setLoading(false) })
  }, [])

  const today = new Date().toISOString().slice(0, 10)
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10)
  const parseDate = (d: string) => { try { return new Date(d).toISOString().slice(0, 10) } catch { return d } }

  const todayResults = results.filter(r => parseDate(r.meeting_date) === today)
  const tomorrowResults = results.filter(r => parseDate(r.meeting_date) === tomorrow)
  const upcomingResults = results.filter(r => parseDate(r.meeting_date) > tomorrow)
    .sort((a, b) => parseDate(a.meeting_date).localeCompare(parseDate(b.meeting_date)))

  // Group upcoming by date
  const upcomingByDate: Record<string, ResultEntry[]> = {}
  upcomingResults.forEach(r => {
    const d = parseDate(r.meeting_date)
    ;(upcomingByDate[d] ||= []).push(r)
  })

  if (loading) return <div className="flex items-center justify-center h-[80vh] text-[var(--text-muted)]">Loading...</div>

  return (
    <div className="max-w-xl mx-auto px-4 py-5 h-[calc(100vh-48px)] overflow-y-auto">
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
          {todayResults.length > 0 && (
            <Section label="Today" count={todayResults.length} dot="bg-bear" results={todayResults} />
          )}
          {tomorrowResults.length > 0 && (
            <Section label="Tomorrow" count={tomorrowResults.length} dot="bg-yellow-400" results={tomorrowResults} />
          )}
          {Object.entries(upcomingByDate).map(([date, entries]) => {
            const d = new Date(date)
            const label = d.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' })
            return <Section key={date} label={label} count={entries.length} results={entries} />
          })}
        </div>
      )}
    </div>
  )
}

function Section({ label, count, dot, results }: {
  label: string; count: number; dot?: string; results: ResultEntry[]
}) {
  return (
    <div>
      <div className="flex items-center gap-2 mb-2 px-1">
        {dot && <div className={`w-1.5 h-1.5 rounded-full ${dot}`} />}
        <span className="text-xs font-semibold uppercase tracking-wide text-[var(--text-muted)]">{label}</span>
        <span className="text-[10px] text-[var(--text-muted)] opacity-50">{count}</span>
      </div>
      <div className="space-y-1">
        {results.map((r, i) => (
          <div key={i} className="card-glow flex items-center gap-3 p-3 rounded-xl border border-[var(--border)] bg-[var(--surface)]">
            <Link href={`/stock/${r.symbol}`} className="text-sm font-medium min-w-[80px] hover:text-accent transition">{r.symbol}</Link>
            <span className="text-[11px] text-[var(--text-muted)] flex-1 truncate">{r.company}</span>
            <span className="text-[10px] text-[var(--text-muted)] font-mono opacity-60">{r.meeting_date}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
