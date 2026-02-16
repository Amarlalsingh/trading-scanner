-- Add user-level watchlists
-- Run in Supabase SQL Editor

-- Add user_id column (null = global default watchlist)
alter table watchlist add column if not exists user_id uuid references auth.users(id);

-- Enable RLS
alter table watchlist enable row level security;

-- Users see their own watchlist + the global default (user_id is null)
create policy "read_own_and_default" on watchlist
  for select using (user_id = auth.uid() or user_id is null);

-- Users can insert/delete their own watchlist entries
create policy "manage_own" on watchlist
  for insert with check (user_id = auth.uid());

create policy "delete_own" on watchlist
  for delete using (user_id = auth.uid());

-- Signals and candles are public (read-only for everyone)
alter table signals enable row level security;
create policy "signals_public_read" on signals for select using (true);

alter table daily_candles enable row level security;
create policy "candles_public_read" on daily_candles for select using (true);
