CREATE TABLE IF NOT EXISTS users (
  email TEXT PRIMARY KEY,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS watchlist_items (
  email TEXT NOT NULL,
  symbol TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (email, symbol)
);

CREATE TABLE IF NOT EXISTS alert_preferences (
  email TEXT PRIMARY KEY,
  result_t_minus_1 INTEGER NOT NULL DEFAULT 1,
  result_live INTEGER NOT NULL DEFAULT 1,
  timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata',
  quiet_hours_start TEXT NOT NULL DEFAULT '22:30',
  quiet_hours_end TEXT NOT NULL DEFAULT '07:30',
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS telegram_connections (
  email TEXT PRIMARY KEY,
  chat_id TEXT NOT NULL,
  username TEXT,
  linked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS telegram_link_tokens (
  token TEXT PRIMARY KEY,
  email TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  used_at TEXT
);

CREATE TABLE IF NOT EXISTS result_alert_log (
  dedupe_key TEXT PRIMARY KEY,
  email TEXT NOT NULL,
  symbol TEXT NOT NULL,
  meeting_date TEXT NOT NULL,
  alert_type TEXT NOT NULL,
  sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_watchlist_email ON watchlist_items(email);
CREATE INDEX IF NOT EXISTS idx_alert_log_email_type ON result_alert_log(email, alert_type, meeting_date);
