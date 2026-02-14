-- Migration: merge insights + detected_signals + stock_daily_scores → signals
-- Run in Supabase SQL Editor

create table if not exists signals (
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
create index idx_signals_confidence on signals(confidence desc);

-- After verifying signals table works, drop old tables:
-- drop table if exists stock_daily_scores;
-- drop table if exists insights;
-- drop table if exists insight_images;
-- drop table if exists detected_signals;
-- drop table if exists insight_types;
