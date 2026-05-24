-- Daily futures open interest by contract.
-- Run in Supabase SQL Editor.

create table if not exists fo_open_interest (
  symbol text not null,
  date date not null,
  expiry date not null,
  instrument text not null,
  open_interest bigint not null,
  oi_change bigint,
  contracts bigint,
  close numeric,
  settle_price numeric,
  created_at timestamptz default now(),
  updated_at timestamptz default now(),
  primary key (symbol, date, expiry, instrument)
);

create index if not exists idx_fo_open_interest_symbol_date
  on fo_open_interest(symbol, date desc);

create index if not exists idx_fo_open_interest_date
  on fo_open_interest(date desc);

create index if not exists idx_fo_open_interest_expiry
  on fo_open_interest(expiry desc);
