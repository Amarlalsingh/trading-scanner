# Trading Scanner

Trading Scanner is an NSE-focused stock scanning platform with:

- a Next.js frontend in `app/`
- a Python backend in `backend-python/`
- Supabase for operational data
- Cloudflare R2 for CDN-style snapshot delivery
- official NSE derivatives open-interest ingestion for F&O symbols

The product scans end-of-day market data, detects chart patterns, scores setups, stores signals, and publishes JSON snapshots consumed by the web app.

For F&O names, the backend can also ingest daily futures open interest from NSE reports into Supabase for derivatives confirmation logic.

## Repository Layout

```text
app/                  Next.js App Router frontend
backend-python/       FastAPI app, scanner, scripts, ML scorer
infra/                SQL schema and migration files
notebooks/            Model training notebook
public/               Static frontend assets
ARCHITECTURE.md       Detailed system architecture
```

## How It Works

High-level flow:

1. EOD market data is synced by the backend pipeline.
2. The scanner detects patterns and computes confirmations.
3. Signals, prices, fundamentals, and market aggregates are written to Supabase.
4. CDN snapshots are exported to Cloudflare R2.
5. The frontend reads mostly from R2, and uses Supabase directly for user-specific state like watchlists.

Key pipeline entrypoint:

- `backend-python/scripts/daily_run.py`

Core scanner and model files:

- `backend-python/app/scanner.py`
- `backend-python/app/ml_scorer.py`
- `backend-python/app/insights_engine/patterns/`

## Frontend

The frontend is a Next.js 14 app using the App Router.

Main pages:

- `/` landing page
- `/scan` scanner dashboard
- `/market` market breadth and relative strength
- `/results` earnings/result analysis
- `/track-record` signal outcomes
- `/admin` internal admin surface

Local setup:

```bash
npm install
cp .env.local.example .env.local
npm run dev
```

Important frontend env vars:

- `NEXT_PUBLIC_SUPABASE_URL`
- `NEXT_PUBLIC_SUPABASE_ANON_KEY`
- `NEXT_PUBLIC_SUPABASE_PROXY_URL`
- `NEXT_PUBLIC_R2_URL`
- `NEXT_PUBLIC_API_URL`
- `ALERTS_SERVICE_URL`
- `ALERTS_SERVICE_TOKEN`
- `NEXTAUTH_URL`
- `NEXTAUTH_SECRET`
- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`

## Backend

The backend provides:

- FastAPI endpoints for quotes, OHLC, signals, results, and admin triggers
- the daily ingest/scan/export pipeline
- market breadth and relative strength computation
- ML-based signal scoring

Local setup:

```bash
cd backend-python
pip install -r requirements.txt
cp .env.example .env
python main.py
```

Important backend env vars:

- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`
- `R2_ACCESS_KEY_ID`
- `R2_SECRET_ACCESS_KEY`
- `R2_BUCKET`
- `ALERTS_SERVICE_URL`
- `INTERNAL_ALERTS_TOKEN`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHANNEL_ID`

## F&O Picks

A daily ranked list of F&O setups for the next session, sent to Telegram and shown
under **Top Picks** on `/derivatives`.

- Universe: `backend-python/config/derivatives_universe.txt` (mirror in `app/lib/derivativesUniverse.ts`)
- Buys: `backend-python/app/fno_setups.py` detects horizontal-support bounces, rising-trendline
  bounces, falling-trendline breakouts, 1-2-3 reversals and high-volume base breakouts. A setup
  is a buy only in tier A (ATR >= 3.4% of price and beating the F&O median over 5 days) or
  tier B (a 1%+ gap-up on the signal day); everything else is shown as a UI watchlist. Entry at
  the next open, stop under the setup's own low, target 4R, max 42 sessions.
- 21 EMA followers: stocks whose own pullbacks to the 21 EMA held >= 75% of the time over the
  last year, flagged when they are back at the EMA. A trend-follow watch, not a tested buy.
- Shorts: `backend-python/app/fno_engine.py` (breakdowns and EMA rejections from the long rules
  run on a mirrored price series), weakest 30% on 12-1 month momentum only.
- Publish: `backend-python/scripts/fno_picks.py` writes `api/fno_picks.json` to R2 and sends
  Telegram once per trading date. It runs inside `daily_run.py` and on its own in
  `.github/workflows/fno-picks.yml`.
- Backtests, before costs:
  - `python scripts/fno_setups_backtest.py --csv-dir DIR` replays the daily buys with the live
    code. Jan 2024 – Oct 2026: +0.24R/trade, 44% winners, ~3 buys a day (2026, which tuning
    never saw: +0.18R). Watchlist setups lose money (−0.30R in 2026).
  - `python scripts/fno_backtest.py --csv-dir DIR` for the short side: +0.13R/trade.
- Tested and left out: washout/capitulation reversals, "quiet breakout" RSI filters, Bollinger
  squeezes, 4-5 day higher-low runs, and EMA-ride entries without per-stock history.

## Data Model

Important storage areas:

- `prices` for latest price snapshots
- `signals` for current actionable signals
- `market_cache` for breadth, sector, RS, and support/resistance payloads
- `result_calendar` and related results tables
- R2 JSON snapshots under `api/*.json`

Schema and migration files live in `infra/` and `setup_database.sql`.

## Deployment

Typical deployment split:

- frontend on Vercel
- backend on Render
- database on Supabase
- CDN snapshots on Cloudflare R2

Project deployment configs:

- `vercel.json`
- `render.yaml`
- `backend-python/render.yaml`

## Documentation

For deeper detail, start with:

- `ARCHITECTURE.md`
- `backend-python/README.md`
- `PATTERN_AUDIT_COMPLETE.md`
- `AUDIT_SESSION_COMPLETE.md`
