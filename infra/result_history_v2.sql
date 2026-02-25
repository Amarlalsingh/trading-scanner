-- Result history: stores historical result-day price reactions per symbol
-- Run in Supabase SQL Editor

create table if not exists result_history (
  symbol text primary key,
  data jsonb not null default '{}',
  updated_at timestamptz default now()
);

-- Auto-update timestamp
create or replace function update_result_history_ts()
returns trigger as $$
begin new.updated_at = now(); return new; end;
$$ language plpgsql;

create trigger result_history_ts before update on result_history
  for each row execute function update_result_history_ts();

-- Public read
alter table result_history enable row level security;
create policy "result_history_public_read" on result_history for select using (true);
