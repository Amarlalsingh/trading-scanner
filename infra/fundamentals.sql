-- Fundamentals cache (market cap, P/E, EPS etc.)
-- Run in Supabase SQL Editor

create table if not exists fundamentals (
  symbol text primary key,
  market_cap bigint,
  pe_ratio float,
  pb_ratio float,
  eps float,
  sector text,
  industry text,
  face_value float,
  updated_at timestamptz default now()
);
