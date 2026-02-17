-- Extended fundamentals table (add Screener.in fields)
-- Run in Supabase SQL Editor

alter table fundamentals add column if not exists sales_growth_ttm float;
alter table fundamentals add column if not exists sales_growth_3y float;
alter table fundamentals add column if not exists profit_growth_ttm float;
alter table fundamentals add column if not exists profit_growth_3y float;
alter table fundamentals add column if not exists opm_latest float;
alter table fundamentals add column if not exists opm_expanding boolean;
alter table fundamentals add column if not exists roe_latest float;
alter table fundamentals add column if not exists roe_improving boolean;
alter table fundamentals add column if not exists roe_3y float;
alter table fundamentals add column if not exists sales_qoq_growth float;
alter table fundamentals add column if not exists profit_qoq_growth float;
alter table fundamentals add column if not exists fundamental_score int default 0;
