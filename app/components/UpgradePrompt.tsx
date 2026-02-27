'use client'
import { useState } from 'react'
import { PAYWALL_ENABLED, PRO_PRICE_INR, RAZORPAY_KEY } from '../lib/paywall'

interface UpgradePromptProps {
  feature: string
  description?: string
  compact?: boolean
}

export function UpgradePrompt({ feature, description, compact = false }: UpgradePromptProps) {
  const [loading, setLoading] = useState(false)

  if (!PAYWALL_ENABLED) return null

  const handleUpgrade = async () => {
    if (!RAZORPAY_KEY) {
      alert('Payment not configured yet. Join @ScanToTrade on Telegram for early access.')
      return
    }
    setLoading(true)
    try {
      // Load Razorpay script dynamically
      const script = document.createElement('script')
      script.src = 'https://checkout.razorpay.com/v1/checkout.js'
      document.body.appendChild(script)
      script.onload = () => {
        const options = {
          key: RAZORPAY_KEY,
          amount: PRO_PRICE_INR * 100, // paise
          currency: 'INR',
          name: 'ScanBreakout Pro',
          description: `Monthly subscription — ₹${PRO_PRICE_INR}/month`,
          prefill: {},
          theme: { color: '#3b82f6' },
          handler: (response: any) => {
            // TODO: verify payment on backend, update subscriptions table
            console.log('Payment success:', response)
            alert('Payment successful! Your Pro access will be activated shortly.')
          },
        }
        const rzp = new (window as any).Razorpay(options)
        rzp.open()
        setLoading(false)
      }
    } catch {
      setLoading(false)
    }
  }

  if (compact) {
    return (
      <button onClick={handleUpgrade} disabled={loading}
        className="text-label text-accent hover:underline flex items-center gap-1">
        <svg className="w-3 h-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
          <path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/>
        </svg>
        Upgrade to Pro
      </button>
    )
  }

  return (
    <div className="rounded-xl border border-accent/20 bg-accent/[0.03] p-4 text-center">
      <div className="text-sm font-semibold mb-1">{feature}</div>
      {description && <p className="text-label text-[var(--text-muted)] mb-3">{description}</p>}
      <button onClick={handleUpgrade} disabled={loading}
        className="px-4 py-2 rounded-lg bg-accent text-white text-sm font-semibold hover:bg-accent/90 transition disabled:opacity-50">
        {loading ? 'Loading...' : `Upgrade to Pro — ₹${PRO_PRICE_INR}/mo`}
      </button>
    </div>
  )
}
