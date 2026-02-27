-- Email subscribers for weekly digest
-- Run in Supabase SQL Editor

create table if not exists subscribers (
  id bigserial primary key,
  email text not null unique,
  created_at timestamptz default now()
);

alter table subscribers enable row level security;
-- Allow anyone to insert (signup), but only service role can read
create policy "subscribers_insert" on subscribers for insert with check (true);
