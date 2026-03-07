'use client'

import { useEffect, useRef, useState } from 'react'
import { supabase } from '../../lib/supabase'

export function useWatchlist(PAYWALL_ENABLED: boolean, PLANS: any) {
  const [list, setList] = useState<string[]>([])
  const [loaded, setLoaded] = useState(false)

  useEffect(() => {
    supabase.from('watchlist').select('symbol').then(({ data }) => {
      setList(data?.map(r => r.symbol) || [])
      setLoaded(true)
    })
  }, [])

  const toggle = async (sym: string) => {
    const { getSession } = await import('next-auth/react')
    const session = await getSession()
    if (!session?.user) {
      import('next-auth/react').then(m => m.signIn('google'))
      return
    }
    setList(prev => {
      if (prev.includes(sym)) {
        supabase.from('watchlist').delete().eq('symbol', sym).then()
        return prev.filter(s => s !== sym)
      }
      if (PAYWALL_ENABLED && prev.length >= PLANS.free.watchlistLimit) {
        alert(`Free plan allows up to ${PLANS.free.watchlistLimit} watchlist stocks. Upgrade to Pro for unlimited.`)
        return prev
      }
      supabase.from('watchlist').upsert({ symbol: sym }).then()
      return [...prev, sym]
    })
  }

  return { list, toggle, has: (s: string) => list.includes(s), loaded }
}

export function AddSymbolModal({ open, onClose, onAdd }: {
  open: boolean
  onClose: () => void
  onAdd: (sym: string) => void
}) {
  const [query, setQuery] = useState('')
  const [suggestions, setSuggestions] = useState<string[]>([])
  const debounce = useRef<any>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (open) { setQuery(''); setSuggestions([]); setTimeout(() => inputRef.current?.focus(), 50) }
  }, [open])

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
        return (a.startsWith(upper) ? 0 : 1) - (b.startsWith(upper) ? 0 : 1) || a.localeCompare(b)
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
          <svg className="w-4 h-4 text-[var(--text-muted)]" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}><circle cx="11" cy="11" r="8" /><path d="m21 21-4.3-4.3" /></svg>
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
