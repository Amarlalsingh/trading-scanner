-- Result calendar cache (populated daily from BSE)
create table if not exists result_calendar (
  symbol text not null,
  company text,
  meeting_date text not null,
  updated_at timestamptz default now(),
  primary key (symbol, meeting_date)
);

create index idx_result_calendar_date on result_calendar(meeting_date);
