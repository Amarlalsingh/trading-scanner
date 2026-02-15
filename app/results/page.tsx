'use client'

import { useState, useEffect } from 'react'
import { supabase } from '../lib/supabase'
import Link from 'next/link'

interface ResultEntry {
  symbol: string
  company: string
  meeting_date: string
}

export default function Results() {
  const [results, setResults] = useState<ResultEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [lastFetched, setLastFetched] = useState<string | null>(null)

  const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'https://trading-scanner-api.onrender.com'

  useEffect(() => { fetchResults() }, [])

  const fetchResults = async () => {
    setLoading(true)
    try {
      // Try cached results first (fast), fall back to live BSE fetch
      const res = await fetch(`${apiUrl}/api/results`)
      if (res.ok) {
        const data = await res.json()
        setResults(data || [])
        setLastFetched(new Date().toLocaleTimeString())
      }
    } catch (e) { console.error(e) }
    finally { setLoading(false) }
  }

  // Group by date
  const today = new Date().toISOString().slice(0, 10)
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10)

  const parseDate = (d: string) => {
    try { return new Date(d).toISOString().slice(0, 10) } catch { return d }
  }

  const todayResults = results.filter(r => parseDate(r.meeting_date) === today)
  const tomorrowResults = results.filter(r => parseDate(r.meeting_date) === tomorrow)
  const upcomingResults = results.filter(r => {
    const d = parseDate(r.meeting_date)
    return d > tomorrow
  }).sort((a, b) => parseDate(a.meeting_date).localeCompare(parseDate(b.meeting_date)))

  if (loading) return <div className="flex items-center justify-center h-[80vh] text-gray-500">Loading results...</div>

  return (
    <div className="max-w-2xl mx-auto p-4">
      <div className="flex items-center gap-4 mb-6">
        <Link href="/" className="text-gray-500 hover:text-white text-sm">← Scanner</Link>
        <h1 className="text-2xl font-bold">📊 Result Calendar</h1>
        <div className="flex-1" />
        <button onClick={fetchResults} className="text-xs text-gray-500 hover:text-white transition">
          ↻ Refresh {lastFetched && <span className="text-gray-600">({lastFetched})</span>}
        </button>
      </div>

      {results.length === 0 ? (
        <div className="text-center py-12 text-gray-500">
          <p className="text-lg mb-2">No upcoming results for watchlist stocks</p>
          <p className="text-sm">Results are fetched from BSE corporate filings</p>
        </div>
      ) : (
        <div className="space-y-6">
          {todayResults.length > 0 && (
            <ResultSection title="🔴 Today" results={todayResults} highlight="red" />
          )}
          {tomorrowResults.length > 0 && (
            <ResultSection title="🟡 Tomorrow" results={tomorrowResults} highlight="yellow" />
          )}
          {upcomingResults.length > 0 && (
            <ResultSection title="📅 Upcoming" results={upcomingResults} />
          )}
        </div>
      )}
    </div>
  )
}

function ResultSection({ title, results, highlight }: {
  title: string; results: ResultEntry[]; highlight?: string
}) {
  return (
    <div className="bg-surface rounded-lg border border-gray-800 p-4">
      <h2 className="font-semibold mb-3">{title}</h2>
      <div className="space-y-2">
        {results.map((r, i) => (
          <div key={i} className={`flex items-center gap-4 p-3 rounded-lg border ${
            highlight === 'red' ? 'bg-red-500/5 border-red-500/20' :
            highlight === 'yellow' ? 'bg-yellow-500/5 border-yellow-500/20' :
            'bg-gray-800/30 border-gray-800/50'
          }`}>
            <Link href={`/stock/${r.symbol}`} className="font-semibold text-sm hover:text-blue-400 transition min-w-[100px]">
              {r.symbol}
            </Link>
            <span className="text-gray-400 text-sm flex-1 truncate">{r.company}</span>
            <span className="text-xs text-gray-500 font-mono">{r.meeting_date}</span>
          </div>
        ))}
      </div>
    </div>
  )
}
