-- Signal history: append-only log of all signals ever detected
-- Run in Supabase SQL Editor

create table if not exists signal_history (
  id bigserial primary key,
  symbol text not null,
  pattern text not null,
  signal_type text not null,
  detected_on date not null,
  confidence float,
  buy_price float,
  stop_loss float,
  target_price float,
  risk_reward float,
  status text,
  outcome text default 'OPEN',
  actual_return_pct float,
  outcome_date date,
  created_at timestamptz default now(),
  unique(symbol, pattern, detected_on)
);

create index idx_signal_history_outcome on signal_history(outcome);
create index idx_signal_history_pattern on signal_history(pattern);

alter table signal_history enable row level security;
create policy "signal_history_public_read" on signal_history for select using (true);
