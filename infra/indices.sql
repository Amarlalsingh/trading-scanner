-- Major index daily OHLC data (Nifty 50, Bank Nifty, sectoral indices, etc.)
create table if not exists indices (
  name text not null,
  date date not null,
  open numeric,
  high numeric,
  low numeric,
  close numeric not null,
  primary key (name, date)
);

create index if not exists idx_indices_name on indices (name);
create index if not exists idx_indices_date on indices (date desc);
