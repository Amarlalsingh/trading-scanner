-- Concall guidance: LLM-extracted guidance from earnings call transcripts
-- Run in Supabase SQL Editor

create table if not exists concall_guidance (
  symbol text not null,
  quarter text not null,
  transcript_url text,
  company_summary text default '',
  guidance jsonb default '[]',
  actuals jsonb default '[]',
  highlights jsonb default '[]',
  risks jsonb default '[]',
  tone text default 'neutral',
  tone_reasoning text default '',
  prev_guidance_met jsonb default '[]',
  key_quote text default '',
  analyst_concerns jsonb default '[]',
  growth_drivers jsonb default '[]',
  market_position jsonb default '{}',
  capex_cycle jsonb default '{}',
  created_at timestamptz default now(),
  primary key (symbol, quarter)
);

create index idx_concall_symbol on concall_guidance(symbol);

alter table concall_guidance enable row level security;
create policy "concall_public_read" on concall_guidance for select using (true);

-- Migration: add columns if table already exists
alter table concall_guidance add column if not exists tone_reasoning text default '';
alter table concall_guidance add column if not exists prev_guidance_met jsonb default '[]';
alter table concall_guidance add column if not exists company_summary text default '';
alter table concall_guidance add column if not exists key_quote text default '';
alter table concall_guidance add column if not exists analyst_concerns jsonb default '[]';
alter table concall_guidance add column if not exists growth_drivers jsonb default '[]';
alter table concall_guidance add column if not exists market_position jsonb default '{}';
alter table concall_guidance add column if not exists capex_cycle jsonb default '{}';
