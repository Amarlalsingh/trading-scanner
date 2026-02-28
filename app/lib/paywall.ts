/**
 * Paywall configuration
 * Set NEXT_PUBLIC_PAYWALL_ENABLED=true to enable paywall
 * When false, all features are free (launch mode)
 */

export const PAYWALL_ENABLED = process.env.NEXT_PUBLIC_PAYWALL_ENABLED === 'true'

export const PLANS = {
  free: {
    watchlistLimit: 10,
    rsStocksLimit: 20,       // max stocks shown in RS panel
    trackRecordLimit: 20,    // max signals shown in track record
    telegramAlerts: 'sotd',  // signal of the day only
    concallDepth: 'tone',    // tone only, no full guidance
  },
  pro: {
    watchlistLimit: Infinity,
    rsStocksLimit: Infinity,
    trackRecordLimit: Infinity,
    telegramAlerts: 'all',
    concallDepth: 'full',
  },
}

export const PRO_PRICE_INR = 299        // per month, billed annually
export const PRO_PRICE_MONTHLY = 399   // per month, billed monthly
export const RAZORPAY_KEY = process.env.NEXT_PUBLIC_RAZORPAY_KEY_ID || ''

// Emails that always get Pro access — set via env var (comma-separated) or hardcode here
const PRO_WHITELIST = new Set(
  (process.env.NEXT_PUBLIC_PRO_WHITELIST || 'amarlalsingh1503@gmail.com')
    .split(',').map(e => e.trim().toLowerCase()).filter(Boolean)
)

/** Check if a user has pro access */
export function isPro(userEmail: string | null | undefined): boolean {
  if (!PAYWALL_ENABLED) return true  // launch mode: everyone is pro
  if (userEmail && PRO_WHITELIST.has(userEmail.toLowerCase())) return true
  // TODO: check Supabase subscriptions table
  return false
}

/** Get effective plan limits */
export function getPlanLimits(userEmail: string | null | undefined) {
  return isPro(userEmail) ? PLANS.pro : PLANS.free
}
