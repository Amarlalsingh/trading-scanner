'use client'

import { useState, useEffect, useRef } from 'react'
import Link from 'next/link'
import { supabase } from '../lib/supabase'

const ADMIN_EMAIL = process.env.NEXT_PUBLIC_ADMIN_EMAIL

export default function Admin() {
  const [auth, setAuth] = useState<'loading' | 'denied' | 'ok'>('loading')
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const [symbols, setSymbols] = useState('')
  const [stats, setStats] = useState<any>(null)
  const [watchlist, setWatchlist] = useState<string[]>([])
  const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'https://trading-scanner-api.onrender.com'

  useEffect(() => {
    import('next-auth/react').then(async ({ getSession, signIn }) => {
      const session = await getSession()
      if (!session?.user) { signIn('google'); return }
      setAuth(session.user.email === ADMIN_EMAIL ? 'ok' : 'denied')
    })
  }, [])

  useEffect(() => { if (auth === 'ok') { fetchStats(); fetchWatchlist() } }, [auth])

  const fetchStats = async () => {
    const s: any = {}
    try { const r = await supabase.from('watchlist').select('symbol', { count: 'exact', head: true }).is('user_id', null); s.watchlist = r.count } catch {}
    try { const r = await supabase.from('signals').select('symbol', { count: 'exact', head: true }); s.signals = r.count } catch {}
    try { const r = await supabase.from('prices').select('ts').order('ts', { ascending: false }).limit(1); s.last_sync = r.data?.[0]?.ts ?? 'No data' } catch {}
    setStats(s)
  }

  const fetchWatchlist = async () => {
    const { data } = await supabase.from('watchlist').select('symbol').is('user_id', null).order('added_at', { ascending: false })
    setWatchlist(data?.map(r => r.symbol) || [])
  }

  const callApi = async (endpoint: string) => {
    setLoading(true); setMessage('')
    try {
      const res = await fetch(`${apiUrl}${endpoint}`, { method: 'POST' })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed')
      setMessage(`✅ ${JSON.stringify(data, null, 2)}`)
      fetchStats()
    } catch (e: any) { setMessage(`❌ ${e.message}`) }
    finally { setLoading(false) }
  }

  const addSymbol = async (sym: string) => {
    if (watchlist.includes(sym)) return
    await supabase.from('watchlist').insert({ symbol: sym, user_id: null })
    fetchWatchlist()
  }

  const removeSymbol = async (sym: string) => {
    await supabase.from('watchlist').delete().eq('symbol', sym).is('user_id', null)
    fetchWatchlist()
  }

  if (auth === 'loading') return <div className="flex items-center justify-center h-[80vh] text-[var(--text-muted)]">Checking access...</div>
  if (auth === 'denied') return <div className="flex items-center justify-center h-[80vh] text-bear">Access denied</div>

  return (
    <div className="max-w-xl mx-auto px-4 py-5 h-[calc(100vh-48px)] overflow-y-auto">
      <div className="flex items-center gap-4 mb-5">
        
        <h1 className="text-lg font-semibold tracking-tight">Admin</h1>
      </div>

      <div className="space-y-4">
        {/* Stats */}
        {stats && (
          <div className="grid grid-cols-3 gap-2">
            {[
              { label: 'Last Sync', value: stats.last_sync },
              { label: 'Watchlist', value: stats.watchlist ?? '—' },
              { label: 'Signals', value: stats.signals ?? '—' },
            ].map((s, i) => (
              <div key={i} className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3">
                <div className="text-[10px] text-[var(--text-muted)] uppercase tracking-wide mb-1">{s.label}</div>
                <div className="font-mono text-sm">{s.value}</div>
              </div>
            ))}
          </div>
        )}

        {/* Scanner */}
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 space-y-3">
          <div className="text-xs font-semibold uppercase tracking-wide text-[var(--text-muted)]">Run Scanner</div>
          <input value={symbols} onChange={e => setSymbols(e.target.value)}
            className="w-full bg-[var(--bg)] border border-[var(--border)] rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:border-accent/50"
            placeholder="TRENT, NETWEB (empty = all)" />
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <button disabled={loading}
              onClick={() => callApi(`/api/run_scanner${symbols ? `?symbols=${symbols}` : ''}`)}
              className="w-full bg-accent/20 hover:bg-accent/30 disabled:opacity-30 text-accent px-4 py-2 rounded-lg text-sm font-medium transition">
              {loading ? 'Running...' : 'Run Scanner'}
            </button>
            <button disabled={loading}
              onClick={() => callApi('/api/run_scanner?universe=derivatives')}
              className="w-full bg-bull/15 hover:bg-bull/25 disabled:opacity-30 text-bull px-4 py-2 rounded-lg text-sm font-medium transition">
              {loading ? 'Running...' : 'Scan Derivatives Universe'}
            </button>
          </div>
        </div>

        {/* Watchlist */}
        <div className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-4 space-y-3">
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-wide text-[var(--text-muted)]">Default Watchlist</span>
            <span className="text-[10px] text-[var(--text-muted)] opacity-50">{watchlist.length}</span>
          </div>
          <button disabled={loading}
            onClick={() => callApi('/api/load_derivatives_universe?replace=true')}
            className="w-full bg-bull/10 hover:bg-bull/20 disabled:opacity-30 text-bull px-4 py-2 rounded-lg text-sm font-medium transition">
            {loading ? 'Loading...' : 'Replace Watchlist With Derivatives Universe'}
          </button>
          <SymbolSearchAdmin onAdd={addSymbol} />
          {watchlist.length > 0 && (
            <div className="flex flex-wrap gap-1.5 max-h-48 overflow-y-auto">
              {watchlist.map(sym => (
                <span key={sym} className="inline-flex items-center gap-1 bg-[var(--surface-light)] text-xs px-2 py-1 rounded-lg border border-[var(--border)]">
                  {sym}
                  <button onClick={() => removeSymbol(sym)} className="text-[var(--text-muted)] hover:text-bear ml-0.5 transition">×</button>
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Output */}
        {message && (
          <pre className={`p-4 rounded-xl text-xs font-mono whitespace-pre-wrap max-h-64 overflow-y-auto border ${
            message.startsWith('✅') ? 'bg-bull/5 text-bull/80 border-bull/10' : 'bg-bear/5 text-bear/80 border-bear/10'
          }`}>{message}</pre>
        )}
      </div>
    </div>
  )
}

function SymbolSearchAdmin({ onAdd }: { onAdd: (sym: string) => void }) {
  const [q, setQ] = useState('')
  const [suggestions, setSuggestions] = useState<string[]>([])
  const [focused, setFocused] = useState(false)
  const debounce = useRef<any>(null)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const handler = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setFocused(false) }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const search = (v: string) => {
    setQ(v)
    clearTimeout(debounce.current)
    if (v.length < 2) { setSuggestions([]); return }
    debounce.current = setTimeout(async () => {
      const { data } = await supabase.from('prices').select('symbol').ilike('symbol', `%${v}%`).limit(20)
      const upper = v.toUpperCase()
      const sorted = (data?.map(r => r.symbol) || []).sort((a: string, b: string) => {
        const aS = a.startsWith(upper) ? 0 : 1, bS = b.startsWith(upper) ? 0 : 1
        return aS - bS || a.localeCompare(b)
      })
      setSuggestions(sorted.slice(0, 8))
    }, 200)
  }

  return (
    <div ref={ref} className="relative">
      <input value={q} onChange={e => search(e.target.value)} onFocus={() => setFocused(true)}
        placeholder="Search symbol to add..."
        className="w-full bg-[var(--bg)] border border-[var(--border)] rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:border-accent/50" />
      {focused && suggestions.length > 0 && (
        <div className="absolute top-full left-0 right-0 mt-1 bg-[var(--surface)] border border-[var(--border)] rounded-xl shadow-lg z-50 max-h-48 overflow-y-auto">
          {suggestions.map(sym => (
            <button key={sym} onClick={() => { onAdd(sym); setQ(''); setSuggestions([]); setFocused(false) }}
              className="w-full text-left px-3 py-2 text-sm font-mono hover:bg-[var(--surface-light)] transition">
              {sym} <span className="text-[var(--text-muted)] text-[10px] ml-2">+ Add</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
