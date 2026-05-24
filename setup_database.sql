-- Trading Scanner Database Setup
-- Copy and paste this entire file into Supabase SQL Editor

-- Daily candles (kept forever)
create table daily_candles (
  symbol text not null,
  ts date not null,
  open double precision,
  high double precision,
  low double precision,
  close double precision,
  volume double precision,
  primary key (symbol, ts)
);

create index idx_daily_candles_symbol_ts on daily_candles(symbol, ts desc);

-- Signals (patterns + indicator confirmations)
create table signals (
  id bigserial primary key,
  symbol text not null,
  pattern text not null,
  signal_type text not null check (signal_type in ('BUY','SELL')),
  detected_on date not null,
  confidence float not null default 0,
  buy_price float,
  stop_loss float,
  target_price float,
  risk_reward float,
  confirmations jsonb default '{}',
  drawing jsonb,
  created_at timestamptz default now(),
  unique(symbol, pattern, detected_on)
);

create index idx_signals_symbol_date on signals(symbol, detected_on desc);
create index idx_signals_detected_on on signals(detected_on desc);

-- Watchlist
create table watchlist (
  symbol text primary key,
  added_at timestamptz default now()
);

-- Result calendar cache (populated daily from BSE)
create table result_calendar (
  symbol text not null,
  company text,
  meeting_date text not null,
  updated_at timestamptz default now(),
  primary key (symbol, meeting_date)
);

create index idx_result_calendar_date on result_calendar(meeting_date);

-- Futures open interest by contract (for F&O confirmation)
create table if not exists fo_open_interest (
  symbol text not null,
  date date not null,
  expiry date not null,
  instrument text not null,
  open_interest bigint not null,
  oi_change bigint,
  contracts bigint,
  close double precision,
  settle_price double precision,
  created_at timestamptz default now(),
  updated_at timestamptz default now(),
  primary key (symbol, date, expiry, instrument)
);

create index if not exists idx_fo_open_interest_symbol_date on fo_open_interest(symbol, date desc);
create index if not exists idx_fo_open_interest_date on fo_open_interest(date desc);
