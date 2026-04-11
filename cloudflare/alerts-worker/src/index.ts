interface D1Result<T = unknown> {
  results?: T[]
}

interface D1PreparedStatement {
  bind(...values: unknown[]): D1PreparedStatement
  first<T = unknown>(): Promise<T | null>
  all<T = unknown>(): Promise<D1Result<T>>
  run(): Promise<unknown>
}

interface D1Database {
  prepare(query: string): D1PreparedStatement
  batch<T = unknown>(statements: D1PreparedStatement[]): Promise<T[]>
}

export interface Env {
  DB: D1Database
  ALERTS_SERVICE_TOKEN: string
  INTERNAL_ALERTS_TOKEN: string
  TELEGRAM_BOT_TOKEN?: string
  TELEGRAM_BOT_USERNAME?: string
  TELEGRAM_WEBHOOK_SECRET?: string
}

type AlertPrefs = {
  resultTMinus1: boolean
  resultLive: boolean
  timezone: string
  quietHoursStart: string
  quietHoursEnd: string
}

const DEFAULT_PREFS: AlertPrefs = {
  resultTMinus1: true,
  resultLive: true,
  timezone: 'Asia/Kolkata',
  quietHoursStart: '22:30',
  quietHoursEnd: '07:30',
}

function json(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8' },
  })
}

function unauthorized() {
  return json({ error: 'Unauthorized' }, 401)
}

function pathParts(url: URL) {
  return url.pathname.split('/').filter(Boolean)
}

function normalizeEmail(input: string) {
  return decodeURIComponent(input).trim().toLowerCase()
}

function normalizeSymbol(input: string) {
  return input.trim().toUpperCase()
}

async function sendTelegramMessage(env: Env, chatId: string, text: string) {
  if (!env.TELEGRAM_BOT_TOKEN || !chatId) return false
  const res = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      chat_id: chatId,
      text,
      parse_mode: 'Markdown',
    }),
  }).catch(() => null)
  return Boolean(res?.ok)
}

async function ensureUser(db: D1Database, email: string) {
  await db.prepare('INSERT OR IGNORE INTO users (email) VALUES (?)').bind(email).run()
  await db.prepare(`
    INSERT OR IGNORE INTO alert_preferences
      (email, result_t_minus_1, result_live, timezone, quiet_hours_start, quiet_hours_end)
    VALUES (?, 1, 1, 'Asia/Kolkata', '22:30', '07:30')
  `).bind(email).run()
}

async function getPrefs(db: D1Database, email: string): Promise<AlertPrefs> {
  await ensureUser(db, email)
  const row = await db.prepare(`
    SELECT result_t_minus_1, result_live, timezone, quiet_hours_start, quiet_hours_end
    FROM alert_preferences WHERE email = ?
  `).bind(email).first<any>()
  if (!row) return DEFAULT_PREFS
  return {
    resultTMinus1: Boolean(row.result_t_minus_1),
    resultLive: Boolean(row.result_live),
    timezone: row.timezone || DEFAULT_PREFS.timezone,
    quietHoursStart: row.quiet_hours_start || DEFAULT_PREFS.quietHoursStart,
    quietHoursEnd: row.quiet_hours_end || DEFAULT_PREFS.quietHoursEnd,
  }
}

async function getTelegram(db: D1Database, email: string) {
  const row = await db.prepare(`
    SELECT username, linked_at, active
    FROM telegram_connections
    WHERE email = ?
  `).bind(email).first<any>()
  return {
    connected: Boolean(row?.active),
    username: row?.username || null,
    linkedAt: row?.linked_at || null,
  }
}

async function readJson(request: Request) {
  return request.json().catch(() => ({}))
}

async function verifyServiceAuth(request: Request, env: Env) {
  return request.headers.get('x-alerts-service-token') === env.ALERTS_SERVICE_TOKEN
}

async function verifyInternalAuth(request: Request, env: Env) {
  return request.headers.get('x-internal-alerts-token') === env.INTERNAL_ALERTS_TOKEN
}

async function createTelegramLinkToken(db: D1Database, email: string, env: Env) {
  await ensureUser(db, email)
  const token = crypto.randomUUID()
  const expiresAt = new Date(Date.now() + 15 * 60 * 1000).toISOString()
  await db.prepare(`
    INSERT INTO telegram_link_tokens (token, email, expires_at)
    VALUES (?, ?, ?)
  `).bind(token, email, expiresAt).run()
  const botName = env.TELEGRAM_BOT_USERNAME || 'ScanBreakoutBot'
  return {
    token,
    botUrl: `https://t.me/${botName}?start=${token}`,
  }
}

async function handleTelegramWebhook(request: Request, env: Env) {
  if (env.TELEGRAM_WEBHOOK_SECRET && request.headers.get('x-telegram-bot-api-secret-token') !== env.TELEGRAM_WEBHOOK_SECRET) {
    return unauthorized()
  }
  const body = await readJson(request) as any
  const message = body?.message
  const text = String(message?.text || '')
  const chatId = String(message?.chat?.id || '')
  if (!text.startsWith('/start ') || !chatId) return json({ ok: true })
  const token = text.slice('/start '.length).trim()
  const link = await env.DB.prepare(`
    SELECT email, expires_at, used_at
    FROM telegram_link_tokens
    WHERE token = ?
  `).bind(token).first<any>()
  if (!link || link.used_at || new Date(link.expires_at).getTime() < Date.now()) {
    await sendTelegramMessage(
      env,
      chatId,
      'This link is invalid or has expired. Go back to ScanBreakout and tap Connect Telegram again.'
    )
    return json({ ok: true, linked: false })
  }
  const username = message?.from?.username ? String(message.from.username) : null
  await ensureUser(env.DB, link.email)
  await env.DB.prepare(`
    INSERT INTO telegram_connections (email, chat_id, username, linked_at, active)
    VALUES (?, ?, ?, CURRENT_TIMESTAMP, 1)
    ON CONFLICT(email) DO UPDATE SET
      chat_id = excluded.chat_id,
      username = excluded.username,
      linked_at = CURRENT_TIMESTAMP,
      active = 1
  `).bind(link.email, chatId, username).run()
  await env.DB.prepare(`
    UPDATE telegram_link_tokens SET used_at = CURRENT_TIMESTAMP WHERE token = ?
  `).bind(token).run()
  await sendTelegramMessage(
    env,
    chatId,
    `Telegram alerts are now linked to *${link.email}*.\n\nAdd stocks to your website watchlist to receive result alerts here.`
  )
  return json({ ok: true, linked: true })
}

async function handleUserRoutes(request: Request, env: Env, url: URL) {
  if (!await verifyServiceAuth(request, env)) return unauthorized()
  const parts = pathParts(url)
  const email = normalizeEmail(parts[2] || '')
  if (!email) return json({ error: 'Missing email' }, 400)

  if (parts[3] === 'watchlist') {
    await ensureUser(env.DB, email)
    if (request.method === 'GET') {
      const rows = await env.DB.prepare(`
        SELECT symbol FROM watchlist_items
        WHERE email = ?
        ORDER BY created_at ASC, symbol ASC
      `).bind(email).all<any>()
      return json({ symbols: (rows.results || []).map((row: any) => row.symbol) })
    }
    if (request.method === 'POST') {
      const body = await readJson(request) as any
      const symbol = normalizeSymbol(String(body.symbol || ''))
      if (!symbol) return json({ error: 'Missing symbol' }, 400)
      await env.DB.prepare('INSERT OR IGNORE INTO watchlist_items (email, symbol) VALUES (?, ?)').bind(email, symbol).run()
      const rows = await env.DB.prepare('SELECT symbol FROM watchlist_items WHERE email = ? ORDER BY created_at ASC, symbol ASC').bind(email).all<any>()
      return json({ symbols: (rows.results || []).map((row: any) => row.symbol) })
    }
    if (request.method === 'DELETE' && parts[4]) {
      const symbol = normalizeSymbol(decodeURIComponent(parts[4]))
      await env.DB.prepare('DELETE FROM watchlist_items WHERE email = ? AND symbol = ?').bind(email, symbol).run()
      const rows = await env.DB.prepare('SELECT symbol FROM watchlist_items WHERE email = ? ORDER BY created_at ASC, symbol ASC').bind(email).all<any>()
      return json({ symbols: (rows.results || []).map((row: any) => row.symbol) })
    }
  }

  if (parts[3] === 'alerts') {
    await ensureUser(env.DB, email)
    if (request.method === 'GET') {
      return json({ preferences: await getPrefs(env.DB, email), telegram: await getTelegram(env.DB, email) })
    }
    if (request.method === 'PUT') {
      const body = await readJson(request) as Partial<AlertPrefs>
      const next = { ...(await getPrefs(env.DB, email)), ...body }
      await env.DB.prepare(`
        INSERT INTO alert_preferences (email, result_t_minus_1, result_live, timezone, quiet_hours_start, quiet_hours_end, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(email) DO UPDATE SET
          result_t_minus_1 = excluded.result_t_minus_1,
          result_live = excluded.result_live,
          timezone = excluded.timezone,
          quiet_hours_start = excluded.quiet_hours_start,
          quiet_hours_end = excluded.quiet_hours_end,
          updated_at = CURRENT_TIMESTAMP
      `).bind(email, next.resultTMinus1 ? 1 : 0, next.resultLive ? 1 : 0, next.timezone, next.quietHoursStart, next.quietHoursEnd).run()
      return json({ preferences: await getPrefs(env.DB, email), telegram: await getTelegram(env.DB, email) })
    }
  }

  if (parts[3] === 'telegram' && parts[4] === 'link-token' && request.method === 'POST') {
    return json(await createTelegramLinkToken(env.DB, email, env))
  }

  return json({ error: 'Not found' }, 404)
}

async function handleInternalRoutes(request: Request, env: Env, url: URL) {
  if (!await verifyInternalAuth(request, env)) return unauthorized()
  const parts = pathParts(url)

  if (parts[1] === 'subscribers' && request.method === 'GET') {
    const rows = await env.DB.prepare(`
      SELECT
        u.email,
        tc.chat_id,
        tc.username,
        ap.result_t_minus_1,
        ap.result_live,
        ap.timezone,
        ap.quiet_hours_start,
        ap.quiet_hours_end,
        GROUP_CONCAT(w.symbol) AS symbols
      FROM users u
      LEFT JOIN telegram_connections tc ON tc.email = u.email AND tc.active = 1
      LEFT JOIN alert_preferences ap ON ap.email = u.email
      LEFT JOIN watchlist_items w ON w.email = u.email
      WHERE tc.chat_id IS NOT NULL
      GROUP BY u.email, tc.chat_id, tc.username, ap.result_t_minus_1, ap.result_live, ap.timezone, ap.quiet_hours_start, ap.quiet_hours_end
    `).all<any>()
    const subscribers = (rows.results || []).map((row: any) => ({
      email: row.email,
      chatId: row.chat_id,
      username: row.username || null,
      symbols: row.symbols ? String(row.symbols).split(',').filter(Boolean) : [],
      preferences: {
        resultTMinus1: Boolean(row.result_t_minus_1),
        resultLive: Boolean(row.result_live),
        timezone: row.timezone || DEFAULT_PREFS.timezone,
        quietHoursStart: row.quiet_hours_start || DEFAULT_PREFS.quietHoursStart,
        quietHoursEnd: row.quiet_hours_end || DEFAULT_PREFS.quietHoursEnd,
      },
    }))
    return json({ subscribers })
  }

  if (parts[1] === 'alerts' && parts[2] === 'logs') {
    if (request.method === 'GET') {
      const meetingDate = url.searchParams.get('meeting_date')
      const alertType = url.searchParams.get('alert_type')
      let sql = 'SELECT dedupe_key FROM result_alert_log WHERE 1 = 1'
      const binds: string[] = []
      if (meetingDate) {
        sql += ' AND meeting_date = ?'
        binds.push(meetingDate)
      }
      if (alertType) {
        sql += ' AND alert_type = ?'
        binds.push(alertType)
      }
      const rows = await env.DB.prepare(sql).bind(...binds).all<any>()
      return json({ dedupeKeys: (rows.results || []).map((row: any) => row.dedupe_key) })
    }
    if (request.method === 'POST') {
      const body = await readJson(request) as any
      const events = Array.isArray(body.events) ? body.events : []
      const statements = events
        .filter((event: any) => event.dedupeKey && event.email && event.symbol && event.meetingDate && event.alertType)
        .map((event: any) => env.DB.prepare(`
          INSERT OR IGNORE INTO result_alert_log (dedupe_key, email, symbol, meeting_date, alert_type)
          VALUES (?, ?, ?, ?, ?)
        `).bind(event.dedupeKey, event.email, event.symbol, event.meetingDate, event.alertType))
      if (statements.length) await env.DB.batch(statements)
      return json({ inserted: statements.length })
    }
  }

  return json({ error: 'Not found' }, 404)
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url)
    const parts = pathParts(url)

    if (parts[0] === 'health') return json({ ok: true })
    if (parts[0] === 'v1' && parts[1] === 'users') return handleUserRoutes(request, env, url)
    if (parts[0] === 'v1' && parts[1] === 'telegram' && parts[2] === 'webhook') return handleTelegramWebhook(request, env)
    if (parts[0] === 'internal') return handleInternalRoutes(request, env, url)

    return json({ error: 'Not found' }, 404)
  },
}
