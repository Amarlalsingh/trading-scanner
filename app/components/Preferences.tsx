'use client'
import { useState, useRef, useEffect } from 'react'
import { usePrefs } from '../lib/prefs'
import { createTelegramLink, fetchUserAlerts, saveUserAlerts } from '../lib/user-api'

const MCAP_OPTIONS = [
  { label: 'All stocks', value: 0 },
  { label: '≥ 500 Cr', value: 500 },
  { label: '≥ 1,000 Cr', value: 1000 },
  { label: '≥ 5,000 Cr', value: 5000 },
  { label: '≥ 10,000 Cr', value: 10000 },
]

export function SetupPopup() {
  const { prefs, update, showSetup, dismissSetup } = usePrefs()
  const [mcap, setMcap] = useState(prefs.minMcap)
  const [step, setStep] = useState<'disclaimer' | 'prefs'>('disclaimer')

  if (!showSetup) return null

  if (step === 'disclaimer') {
    return (
      <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 backdrop-blur-sm">
        <div className="bg-[var(--surface)] border border-[var(--border)] rounded-2xl p-6 w-[380px] shadow-2xl">
          <h2 className="text-base font-semibold mb-2">Important Disclaimer</h2>
          <div className="text-xs text-[var(--text-muted)] space-y-2 mb-5">
            <p>This tool detects chart patterns and technical indicators for <span className="text-[var(--text)]">educational and informational purposes only</span>.</p>
            <p>• We are <span className="text-[var(--text)]">not registered</span> with SEBI as a Research Analyst or Investment Adviser.</p>
            <p>• Nothing on this platform constitutes a buy, sell, or hold recommendation.</p>
            <p>• Past patterns do not guarantee future results. Markets involve risk of loss.</p>
            <p>• Always consult a qualified, SEBI-registered financial advisor before making investment decisions.</p>
          </div>
          <button onClick={() => setStep('prefs')}
            className="w-full py-2 rounded-lg bg-accent/15 text-accent text-sm font-medium hover:bg-accent/25 transition">
            I Understand
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="bg-[var(--surface)] border border-[var(--border)] rounded-2xl p-6 w-[380px] shadow-2xl">
        <h2 className="text-base font-semibold mb-1">Welcome to Scanr</h2>
        <p className="text-xs text-[var(--text-muted)] mb-4">Your NSE pattern detection & market analysis tool.</p>

        {/* Feature overview */}
        <div className="space-y-2 mb-5">
          <div className="flex gap-3 items-start p-2.5 rounded-xl bg-[var(--surface-light)]/50">
            <span className="text-sm mt-0.5">📊</span>
            <div>
              <div className="text-xs font-medium">Scan</div>
              <div className="text-[10px] text-[var(--text-muted)]">Chart patterns, EMA surfers, 52W breakouts with technical scores</div>
            </div>
          </div>
          <div className="flex gap-3 items-start p-2.5 rounded-xl bg-[var(--surface-light)]/50">
            <span className="text-sm mt-0.5">💪</span>
            <div>
              <div className="text-xs font-medium">Market</div>
              <div className="text-[10px] text-[var(--text-muted)]">Relative strength, sector rotation, market breadth & health</div>
            </div>
          </div>
          <div className="flex gap-3 items-start p-2.5 rounded-xl bg-[var(--surface-light)]/50">
            <span className="text-sm mt-0.5">📅</span>
            <div>
              <div className="text-xs font-medium">Results</div>
              <div className="text-[10px] text-[var(--text-muted)]">Earnings calendar, result-day reactions, concall guidance & quarterly trends</div>
            </div>
          </div>
        </div>

        {/* Market cap preference */}
        <div className="mb-5">
          <label className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-1 block">Min Market Cap</label>
          <p className="text-[10px] text-[var(--text-muted)] mb-2 opacity-60">Filter out small/micro caps. Change anytime from your profile.</p>
          <div className="grid grid-cols-2 gap-1.5">
            {MCAP_OPTIONS.map(opt => (
              <button key={opt.value} onClick={() => setMcap(opt.value)}
                className={`px-3 py-2 rounded-lg text-xs font-medium transition border ${
                  mcap === opt.value ? 'border-accent/40 bg-accent/10 text-accent' : 'border-[var(--border)] text-[var(--text-muted)] hover:border-accent/20'
                }`}>
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <button onClick={() => { update({ minMcap: mcap }); dismissSetup() }}
          className="w-full py-2 rounded-lg bg-accent/15 text-accent text-sm font-medium hover:bg-accent/25 transition">
          Continue
        </button>
      </div>
    </div>
  )
}

export function ProfileMenu({ user, onSignOut }: { user: { email?: string | null }; onSignOut: () => void }) {
  const { prefs, update } = usePrefs()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const [alertsLoading, setAlertsLoading] = useState(false)
  const [alertsLoaded, setAlertsLoaded] = useState(false)
  const [telegramConnected, setTelegramConnected] = useState(false)
  const [telegramUsername, setTelegramUsername] = useState<string | null>(null)
  const [telegramNotice, setTelegramNotice] = useState<string | null>(null)
  const [alertPrefs, setAlertPrefs] = useState({
    resultTMinus1: true,
    resultLive: true,
    quietHoursStart: '22:30',
    quietHoursEnd: '07:30',
    timezone: 'Asia/Kolkata',
  })

  useEffect(() => {
    const handler = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [])

  const initial = (user.email?.[0] || '?').toUpperCase()

  const [isDark, setIsDark] = useState(false)
  useEffect(() => { setIsDark(document.documentElement.classList.contains('dark')) }, [open])

  useEffect(() => {
    if (!open || alertsLoaded || !user.email) return
    setAlertsLoading(true)
    fetchUserAlerts()
      .then(data => {
        setAlertPrefs(data.preferences)
        setTelegramConnected(Boolean(data.telegram.connected))
        setTelegramUsername(data.telegram.username || null)
        setTelegramNotice(null)
        setAlertsLoaded(true)
      })
      .catch(() => {})
      .finally(() => setAlertsLoading(false))
  }, [open, alertsLoaded, user.email])

  const toggleTheme = () => {
    const next = !isDark
    document.documentElement.classList.toggle('dark', next)
    localStorage.theme = next ? 'dark' : 'light'
    setIsDark(next)
  }

  const updateAlerts = async (partial: Partial<typeof alertPrefs>) => {
    const next = { ...alertPrefs, ...partial }
    setAlertPrefs(next)
    try {
      const data = await saveUserAlerts(partial)
      setAlertPrefs(data.preferences)
      setTelegramConnected(Boolean(data.telegram.connected))
      setTelegramUsername(data.telegram.username || null)
    } catch {}
  }

  const connectTelegram = async () => {
    try {
      const data = await createTelegramLink()
      setTelegramNotice('Telegram opened. Press Start in the bot chat to finish linking.')
      window.open(data.botUrl, '_blank', 'noopener,noreferrer')
    } catch (error: any) {
      const message = typeof error?.message === 'string' && error.message ? error.message : 'Telegram connect failed.'
      alert(message)
    }
  }

  return (
    <div ref={ref} className="relative">
      <button onClick={() => setOpen(!open)}
        className="w-7 h-7 rounded-full bg-accent/20 text-accent text-[10px] font-bold flex items-center justify-center hover:bg-accent/30 transition"
        title={user.email || ''}>
        {initial}
      </button>
      {open && (
        <div className="absolute right-0 top-full mt-2 w-[240px] bg-[var(--surface)] border border-[var(--border)] rounded-xl shadow-xl z-50 p-3 space-y-3">
          <div className="text-[10px] text-[var(--text-muted)] truncate">{user.email}</div>

          {/* Market Cap */}
          <div>
            <label className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)] mb-1.5 block">Min Market Cap</label>
            <div className="flex flex-wrap gap-1">
              {MCAP_OPTIONS.map(opt => (
                <button key={opt.value} onClick={() => update({ minMcap: opt.value })}
                  className={`px-2 py-1 rounded-lg text-[10px] font-medium transition border ${
                    prefs.minMcap === opt.value ? 'border-accent/40 bg-accent/10 text-accent' : 'border-[var(--border)] text-[var(--text-muted)]'
                  }`}>
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {/* Theme */}
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">Theme</span>
            <button onClick={toggleTheme} className="text-xs text-[var(--text-muted)] hover:text-[var(--text)] transition">
              {isDark ? '☀ Light' : '🌙 Dark'}
            </button>
          </div>

          <div className="pt-2 border-t border-[var(--border)] space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">Telegram Alerts</span>
              <button onClick={connectTelegram} className="text-[10px] text-accent hover:underline">
                {telegramConnected ? 'Reconnect' : 'Connect'}
              </button>
            </div>
            <div className="text-[10px] text-[var(--text-muted)]">
              {alertsLoading
                ? 'Loading alert settings...'
                : telegramConnected
                  ? `Connected${telegramUsername ? ` as @${telegramUsername}` : ''}. Add stocks to your watchlist to receive result alerts here.`
                  : telegramNotice || 'Connect the bot to receive watchlist result alerts.'}
            </div>
            <label className="flex items-center justify-between text-[10px] text-[var(--text-muted)]">
              <span>Result tomorrow</span>
              <input type="checkbox" className="accent-[var(--accent)]" checked={alertPrefs.resultTMinus1} onChange={e => updateAlerts({ resultTMinus1: e.target.checked })} />
            </label>
            <label className="flex items-center justify-between text-[10px] text-[var(--text-muted)]">
              <span>Result live</span>
              <input type="checkbox" className="accent-[var(--accent)]" checked={alertPrefs.resultLive} onChange={e => updateAlerts({ resultLive: e.target.checked })} />
            </label>
          </div>

          <div className="pt-2 border-t border-[var(--border)] space-y-1.5">
            <a href="https://docs.google.com/forms/d/e/1FAIpQLSduNqEgk0B2JbYlyY1VQYKvnjkWT1OYENRZ9BPadcedRCcPoA/viewform" target="_blank" rel="noopener"
              className="block text-[10px] text-[var(--text-muted)] hover:text-accent transition">
              💬 Send feedback
            </a>
            <button onClick={onSignOut} className="w-full text-left text-[10px] text-[var(--text-muted)] hover:text-bear transition">
              Sign out
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
