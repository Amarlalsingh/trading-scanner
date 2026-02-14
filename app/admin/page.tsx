'use client'

import { useState } from 'react'
import Link from 'next/link'

export default function Admin() {
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const [symbols, setSymbols] = useState('RELIANCE,TCS,INFY')

  const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'https://trading-scanner-api.onrender.com'

  const callApi = async (endpoint: string, method = 'POST') => {
    setLoading(true)
    setMessage('')
    try {
      const res = await fetch(`${apiUrl}${endpoint}`, { method })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Request failed')
      setMessage(`✅ ${JSON.stringify(data, null, 2)}`)
    } catch (e: any) {
      setMessage(`❌ ${e.message}`)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="max-w-2xl mx-auto p-4">
      <div className="flex items-center gap-4 mb-6">
        <Link href="/" className="text-gray-500 hover:text-white text-sm">← Back</Link>
        <h1 className="text-2xl font-bold">Admin Panel</h1>
      </div>

      <div className="space-y-4">
        {/* Symbols input */}
        <div className="bg-surface rounded-lg border border-gray-800 p-4">
          <label className="text-sm text-gray-400 block mb-2">Symbols (comma-separated)</label>
          <input
            value={symbols}
            onChange={e => setSymbols(e.target.value)}
            className="w-full bg-gray-900 border border-gray-700 rounded px-3 py-2 text-sm font-mono"
            placeholder="RELIANCE,TCS,INFY"
          />
        </div>

        {/* Actions */}
        <div className="bg-surface rounded-lg border border-gray-800 p-4 space-y-3">
          <h2 className="font-semibold mb-2">Data Operations</h2>

          <button disabled={loading} onClick={() => callApi(`/api/trigger_backfill?symbols=${symbols}`)}
            className="w-full bg-blue-600 hover:bg-blue-700 disabled:bg-gray-700 text-white px-4 py-2 rounded text-sm transition">
            {loading ? 'Running...' : '📥 Ingest EOD2 Data → Supabase'}
          </button>

          <button disabled={loading} onClick={() => callApi(`/api/run_scanner?symbols=${symbols}`)}
            className="w-full bg-purple-600 hover:bg-purple-700 disabled:bg-gray-700 text-white px-4 py-2 rounded text-sm transition">
            {loading ? 'Running...' : '🔍 Run Scanner (RSI, EMA, Breakout)'}
          </button>

          <button disabled={loading} onClick={() => callApi('/health', 'GET')}
            className="w-full bg-gray-700 hover:bg-gray-600 disabled:bg-gray-800 text-white px-4 py-2 rounded text-sm transition">
            {loading ? 'Checking...' : '❤️ Health Check'}
          </button>
        </div>

        {/* Output */}
        {message && (
          <pre className={`p-4 rounded-lg text-sm font-mono whitespace-pre-wrap ${
            message.startsWith('✅') ? 'bg-bull/10 text-bull border border-bull/20' : 'bg-bear/10 text-bear border border-bear/20'
          }`}>
            {message}
          </pre>
        )}
      </div>
    </div>
  )
}
