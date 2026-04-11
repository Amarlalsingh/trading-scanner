type RequestInitLike = RequestInit & { next?: { revalidate?: number } }

const ALERTS_BASE_URL = (process.env.ALERTS_SERVICE_URL || '').replace(/\/$/, '')
const ALERTS_SERVICE_TOKEN = process.env.ALERTS_SERVICE_TOKEN || ''

export interface AlertPreferences {
  resultTMinus1: boolean
  resultLive: boolean
  quietHoursStart: string
  quietHoursEnd: string
  timezone: string
}

export interface TelegramConnection {
  connected: boolean
  username?: string | null
  linkedAt?: string | null
}

export interface UserWatchlistResponse {
  symbols: string[]
}

export interface UserAlertsResponse {
  preferences: AlertPreferences
  telegram: TelegramConnection
}

function ensureConfigured() {
  if (!ALERTS_BASE_URL) {
    throw new Error('ALERTS_SERVICE_URL is not configured')
  }
}

async function callService<T>(path: string, init: RequestInitLike = {}): Promise<T> {
  ensureConfigured()
  const headers = new Headers(init.headers)
  if (ALERTS_SERVICE_TOKEN) headers.set('x-alerts-service-token', ALERTS_SERVICE_TOKEN)
  if (!headers.has('content-type') && init.body) headers.set('content-type', 'application/json')
  const res = await fetch(`${ALERTS_BASE_URL}${path}`, { ...init, headers, cache: 'no-store' })
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    throw new Error(text || `Alert service error: ${res.status}`)
  }
  if (res.status === 204) return undefined as T
  return res.json()
}

export function defaultAlertPreferences(timezone = 'Asia/Kolkata'): AlertPreferences {
  return {
    resultTMinus1: true,
    resultLive: true,
    quietHoursStart: '22:30',
    quietHoursEnd: '07:30',
    timezone,
  }
}

export async function getUserWatchlist(email: string) {
  return callService<UserWatchlistResponse>(`/v1/users/${encodeURIComponent(email)}/watchlist`)
}

export async function addUserWatchlistSymbol(email: string, symbol: string) {
  return callService<UserWatchlistResponse>(`/v1/users/${encodeURIComponent(email)}/watchlist`, {
    method: 'POST',
    body: JSON.stringify({ symbol }),
  })
}

export async function deleteUserWatchlistSymbol(email: string, symbol: string) {
  return callService<UserWatchlistResponse>(`/v1/users/${encodeURIComponent(email)}/watchlist/${encodeURIComponent(symbol)}`, {
    method: 'DELETE',
  })
}

export async function getUserAlerts(email: string) {
  return callService<UserAlertsResponse>(`/v1/users/${encodeURIComponent(email)}/alerts`)
}

export async function updateUserAlerts(email: string, preferences: Partial<AlertPreferences>) {
  return callService<UserAlertsResponse>(`/v1/users/${encodeURIComponent(email)}/alerts`, {
    method: 'PUT',
    body: JSON.stringify(preferences),
  })
}

export async function createTelegramLinkToken(email: string) {
  return callService<{ token: string; botUrl: string }>(`/v1/users/${encodeURIComponent(email)}/telegram/link-token`, {
    method: 'POST',
  })
}
