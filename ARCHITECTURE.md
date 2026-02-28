# ScanBreakout — Project Architecture

## Overview

ScanBreakout (scanbreakout.com) is a rule-based + ML-enhanced stock scanner for NSE-listed Indian stocks.
It detects chart patterns, scores them with a trained LightGBM model, and delivers alerts via Telegram.

## System Architecture

```
EOD2 (NSE price data)
    ↓
backend-python/scripts/daily_run.py  (runs via GitHub Actions at 5 PM IST)
    ↓
Pattern Scanner → ML Scorer → Supabase DB
    ↓
export_cdn.py → Cloudflare R2 (JSON snapshots)
    ↓
Next.js frontend (Vercel) ← fetches from R2 CDN
    ↓
User browser
```

## Key Design Decisions

### Why R2 CDN instead of direct Supabase queries?
Supabase is blocked by Indian ISPs. The frontend fetches pre-built JSON snapshots from
Cloudflare R2 via a Cloudflare Worker proxy. This bypasses the ISP block entirely.

### Why NextAuth instead of Supabase Auth?
Supabase Auth (supabase.co domain) is also blocked in India. NextAuth with Google OAuth
uses Google's servers for authentication, which are not blocked.

### Why LightGBM instead of XGBoost?
LightGBM uses ~3x less RAM and trains ~2x faster. Critical for Colab free tier (13.6GB RAM).

### Why EOD2 for price data?
Free, comprehensive NSE data going back 30 years for large caps. Split-adjusted.
Alternative: Zerodha Kite API (requires broker account).

## Data Flow

### Daily Pipeline (daily_run.py)
1. Sync EOD2 — fetch latest NSE OHLCV data
2. Ingest stocks — split-adjust, store as CSVs on R2
3. Ingest indices — Nifty 50, Bank Nifty, etc.
4. Refresh prices — today/yesterday close in Supabase
5. Refresh market — sector performance + relative strength
6. Market breadth — % stocks above SMA, 52W highs/lows
7. Full-universe RS — top 50 stocks by relative strength
8. Run scanner — detect patterns, S/R levels, signals
9. Export to CDN — JSON snapshots for frontend
10. Refresh outcomes — update track record
11. Notifications — Telegram alerts + Twitter posts

### ML Pipeline (run manually, quarterly)
1. label_data.py — label every stock-day by price outcome (+8% before -3% in 30 days)
2. extract_features.py — build 60-day feature windows (28 features × 60 days)
3. Colab: train_model.ipynb — train LightGBM, save signal_scorer.pkl
4. Wire into scanner — ml_scorer.py scores each signal at inference time

## Pattern Detection

### Rule-based patterns (chart_patterns.py, new_patterns.py)
- 52W Breakout (momentum.py)
- EMA Surfer 9/21/50/63 (surfer.py)
- VCP — Volatility Contraction Pattern (Minervini)
- NR7 — Narrowest Range in 7 days
- Bullish/Bearish Engulfing
- Supertrend Crossover
- MACD Crossover
- RSI Divergence
- Fibonacci Retracement Bounce
- Pivot R1/R2 Breakout
- Descending/Ascending Trendline Break
- Head & Shoulders / Inverse H&S (weekly)
- Double Top / Double Bottom (weekly)
- Harmonic patterns: Gartley, Bat, Butterfly, Crab

### Disabled patterns (poor backtest results)
- Bull Flag (11% win rate)
- Cup & Handle (0% win rate)
- Symmetrical Triangle (unreliable)

### ML scoring (ml_scorer.py)
- Model: LightGBM trained on 2.47M labeled stock-days (5 years, 3000 NSE stocks)
- AUC: 0.619 | Threshold: 0.65 | Win rate at threshold: 60.3%
- Top features: low_pct, bb_width, volume_ratio, log_volume, open_pct
- Signals below threshold excluded from Telegram alerts and track record
- All signals still shown in scan page UI

## Frontend Pages

| Page | Path | Description |
|------|------|-------------|
| Landing | / | Hero, signal preview, features, FAQ |
| Scanner | /scan | Stock list + chart + signal details |
| Market | /market | Breadth, sector rotation, RS ranking |
| Results | /results | Earnings calendar + concall analysis |
| Track Record | /track-record | Backtest results by pattern |
| Pricing | /pricing | Hidden until PAYWALL_ENABLED=true |
| Privacy | /privacy | Required for Google OAuth verification |
| Terms | /terms | Required for Google OAuth verification |

## Environment Variables

### Vercel (frontend)
```
NEXT_PUBLIC_SUPABASE_URL
NEXT_PUBLIC_SUPABASE_ANON_KEY
NEXT_PUBLIC_SUPABASE_PROXY_URL=https://trading-scanner.amarlalsingh1503.workers.dev/supabase
NEXT_PUBLIC_R2_URL=https://trading-scanner.amarlalsingh1503.workers.dev
NEXT_PUBLIC_PAYWALL_ENABLED=false  (set true to enable paywall)
NEXT_PUBLIC_PRO_WHITELIST=amarlalsingh1503@gmail.com
NEXT_PUBLIC_RAZORPAY_KEY_ID=rzp_live_xxxx  (when ready)
NEXTAUTH_URL=https://www.scanbreakout.com
NEXTAUTH_SECRET=<generated>
GOOGLE_CLIENT_ID=<from Google Cloud Console>
GOOGLE_CLIENT_SECRET=<from Google Cloud Console>
```

### GitHub Actions (backend)
```
SUPABASE_URL
SUPABASE_SERVICE_KEY
R2_ACCESS_KEY_ID
R2_SECRET_ACCESS_KEY
R2_BUCKET
GEMINI_API_KEY
TELEGRAM_BOT_TOKEN
TELEGRAM_CHANNEL_ID
TWITTER_API_KEY
TWITTER_API_SECRET
TWITTER_ACCESS_TOKEN
TWITTER_ACCESS_SECRET
```

## Monetization

- Paywall: controlled by NEXT_PUBLIC_PAYWALL_ENABLED flag
- Payment: Razorpay (UPI, cards, net banking)
- Plans: Free (10 watchlist stocks) / Pro ₹399/mo or ₹299/mo annual
- Subscriptions table: infra/subscriptions.sql

## Key Files

```
backend-python/
  app/
    scanner.py              — Main pattern scanner
    ml_scorer.py            — LightGBM inference
    surfer.py               — EMA surfer detector
    momentum.py             — 52W breakout detector
    strategy_params.py      — Loads optimized params from config/
    market_utils.py         — Shared regime/breadth utilities
    insights_engine/patterns/
      chart_patterns.py     — H&S, double top/bottom, VCP, flags, trendlines
      new_patterns.py       — NR7, engulfing, supertrend, MACD, RSI div, fib, pivot
      harmonics.py          — Gartley, Bat, Butterfly, Crab
  models/
    signal_scorer.pkl       — Trained LightGBM model (1.4MB)
  config/
    optimized_params.json   — Best params from optimizer (auto-generated)
  scripts/
    daily_run.py            — Main daily pipeline
    export_cdn.py           — R2 JSON export
    notify_daily.py         — Telegram + Twitter notifications
    backtest.py             — Historical backtest with EMA-trailing exit
    optimize.py             — Walk-forward parameter optimizer
    label_data.py           — Independent ML label generation
    extract_features.py     — ML feature extraction (28 features × 60 days)

app/
  scan/page.tsx             — Scanner UI
  market/page.tsx           — Market dashboard
  results/page.tsx          — Earnings results
  track-record/page.tsx     — Signal track record
  lib/
    paywall.ts              — Paywall config + isPro()
    cdn.ts                  — CDN fetch helper
  components/
    StockChart.tsx          — Interactive chart with measure tool
    chart/
      maUtils.ts            — MA computation utilities
      candleData.ts         — Candle fetching utilities
  scan/components/
    StockListItem.tsx       — Stock card component
    SignalDetail.tsx        — Signal panel component
    WatchlistUtils.tsx      — Watchlist hook + modal

notebooks/
  train_model.ipynb         — Colab notebook for ML training
```
