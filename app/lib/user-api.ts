'use client'

import type { AlertPreferences, UserAlertsResponse, UserWatchlistResponse } from './alert-service'

async function parseJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => '')
    throw new Error(text || `Request failed: ${res.status}`)
  }
  return res.json()
}

export async function fetchUserWatchlist(): Promise<UserWatchlistResponse> {
  return parseJson(await fetch('/api/user/watchlist', { cache: 'no-store' }))
}

export async function addWatchlistSymbol(symbol: string): Promise<UserWatchlistResponse> {
  return parseJson(await fetch('/api/user/watchlist', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ symbol }),
  }))
}

export async function removeWatchlistSymbol(symbol: string): Promise<UserWatchlistResponse> {
  return parseJson(await fetch(`/api/user/watchlist?symbol=${encodeURIComponent(symbol)}`, {
    method: 'DELETE',
  }))
}

export async function fetchUserAlerts(): Promise<UserAlertsResponse> {
  return parseJson(await fetch('/api/user/alerts', { cache: 'no-store' }))
}

export async function saveUserAlerts(preferences: Partial<AlertPreferences>): Promise<UserAlertsResponse> {
  return parseJson(await fetch('/api/user/alerts', {
    method: 'PUT',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(preferences),
  }))
}

export async function createTelegramLink(): Promise<{ token: string; botUrl: string }> {
  return parseJson(await fetch('/api/user/telegram/link', {
    method: 'POST',
  }))
}
