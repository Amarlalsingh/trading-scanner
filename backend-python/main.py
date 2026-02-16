from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
import os

load_dotenv()

from app.supabase_client import get_supabase_client

app = FastAPI(title="Trading Scanner API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

def sb():
    return get_supabase_client()

# ── Health ──────────────────────────────────────────────

@app.get("/")
async def root():
    return {"status": "running", "version": "3.0"}

@app.get("/health")
async def health():
    return {"status": "ok"}

# ── OHLC from Supabase ─────────────────────────────────

@app.get("/api/ohlc")
async def get_ohlc(symbol: str, days: int = 365):
    r = sb().table("daily_candles") \
        .select("ts,open,high,low,close,volume") \
        .eq("symbol", symbol.upper()) \
        .order("ts", desc=True).limit(days).execute()
    if not r.data:
        raise HTTPException(404, f"No data for {symbol}")
    return [{"time": c["ts"], "open": c["open"], "high": c["high"],
             "low": c["low"], "close": c["close"], "volume": c["volume"]}
            for c in reversed(r.data)]

# ── Quote (latest candle) ──────────────────────────────

@app.get("/api/quote/{symbol}")
async def get_quote(symbol: str):
    r = sb().table("daily_candles") \
        .select("*").eq("symbol", symbol.upper()) \
        .order("ts", desc=True).limit(2).execute()
    if not r.data:
        raise HTTPException(404, f"No data for {symbol}")
    latest = r.data[0]
    prev = r.data[1] if len(r.data) > 1 else latest
    change = latest["close"] - prev["close"]
    pct = (change / prev["close"] * 100) if prev["close"] else 0
    return {
        "symbol": symbol.upper(), "date": latest["ts"],
        "price": latest["close"], "open": latest["open"],
        "high": latest["high"], "low": latest["low"],
        "volume": latest["volume"],
        "change": round(change, 2), "change_percent": round(pct, 2),
    }

# ── Signals for a symbol ───────────────────────────────

@app.get("/api/signals/{symbol}")
async def get_signals(symbol: str):
    r = sb().table("signals") \
        .select("*") \
        .eq("symbol", symbol.upper()) \
        .order("detected_on", desc=True).limit(50).execute()
    return r.data or []

# ── Market data ────────────────────────────────────────

@app.get("/api/sectors")
async def get_sectors():
    """Sector strength: week-over-week performance for all NSE sectoral indices."""
    from app.market_data import get_sector_performance
    return get_sector_performance()

@app.get("/api/strength")
async def get_strength():
    """Relative strength: stocks outperforming Nifty 50."""
    wl = sb().table("watchlist").select("symbol").execute()
    symbols = [row["symbol"] for row in wl.data] if wl.data else []
    from app.market_data import get_relative_strength
    return get_relative_strength(symbols)

@app.get("/api/surfers")
async def get_surfers():
    """Surfer stocks: riding above key EMAs."""
    wl = sb().table("watchlist").select("symbol").execute()
    symbols = [row["symbol"] for row in wl.data] if wl.data else []
    from app.surfer import detect_surfers
    from app.supabase_client import get_candles_for_symbol
    import pandas as pd
    results = []
    for sym in symbols:
        candles = get_candles_for_symbol(sym, days=100)
        if not candles: continue
        df = pd.DataFrame(candles)
        df['ts'] = pd.to_datetime(df['ts'])
        df = df.sort_values('ts').reset_index(drop=True)
        results.extend(detect_surfers(df, sym))
    results.sort(key=lambda r: ({'ENTRY': 0, 'EXIT': 1, 'NEAR_EMA': 2, 'CAUTION': 3, 'SURFING': 4}.get(r['status'], 5), -r['bounces']))
    return results

# ── Results calendar ───────────────────────────────────

@app.get("/api/results")
async def get_results():
    """Get cached result calendar for watchlist stocks."""
    r = sb().table("result_calendar").select("*").order("meeting_date").execute()
    return r.data or []

@app.post("/api/results/refresh")
async def refresh_results():
    """Fetch latest result calendar from BSE and cache it."""
    wl = sb().table("watchlist").select("symbol").execute()
    symbols = [row["symbol"] for row in wl.data] if wl.data else []
    if not symbols:
        return {"message": "No watchlist stocks"}
    from app.news import fetch_news_for_symbols
    news = fetch_news_for_symbols(symbols)
    results = news.get("results", [])
    if results:
        rows = [{"symbol": r["symbol"], "company": r.get("company", ""), "meeting_date": r["meeting_date"]} for r in results]
        sb().table("result_calendar").upsert(rows).execute()
    return {"message": f"Cached {len(results)} results", "results": results}

# ── News ───────────────────────────────────────────────

@app.get("/api/news")
async def get_news(days_back: int = 0):
    """Fetch BSE news, result calendar, and actions for watchlist stocks."""
    r = sb().table("watchlist").select("symbol").execute()
    symbols = [row["symbol"] for row in r.data]
    if not symbols:
        return {"results": [], "announcements": [], "actions": []}
    from app.news import fetch_news_for_symbols
    return fetch_news_for_symbols(symbols, days_back=days_back)

# ── Admin: Trigger sync (ingest EOD2 CSVs → Supabase) ─

@app.post("/api/trigger_backfill")
async def trigger_backfill(symbols: str = "", full: bool = False):
    os.environ.setdefault("EOD2_DAILY_DIR",
        os.path.abspath(os.path.join(os.path.dirname(__file__), "eod2", "src", "eod2_data", "daily")))
    from app.ingest import ingest_daily_data
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()] or None
    ingest_daily_data(symbols=sym_list, full=full)
    return {"message": "Backfill complete", "symbols": sym_list or "all"}

# ── Admin: Run scanner ─────────────────────────────────

# ── Admin: Run scanner ─────────────────────────────────

@app.get("/api/news")
async def get_news(days_back: int = 0):
    """Fetch BSE news, result calendar, and actions for watchlist stocks."""
    r = sb().table("watchlist").select("symbol").execute()
    symbols = [row["symbol"] for row in r.data]
    if not symbols:
        return {"results": [], "announcements": [], "actions": []}
    from app.news import fetch_news_for_symbols
    return fetch_news_for_symbols(symbols, days_back=days_back)

@app.post("/api/run_scanner")
async def run_scanner(symbols: str = "", limit: int = 0):
    import asyncio
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not sym_list:
        # Get distinct symbols that have candle data
        r = sb().table("watchlist").select("symbol").execute()
        sym_list = [row["symbol"] for row in r.data]
    if limit:
        sym_list = sym_list[:limit]

    from app.scanner import run_scanner_for_symbol

    # If small batch, run synchronously
    if len(sym_list) <= 20:
        results = {}
        for sym in sym_list:
            try:
                await run_scanner_for_symbol(sym)
                results[sym] = "ok"
            except Exception as e:
                results[sym] = str(e)
        return {"message": f"Scanned {len(sym_list)} stocks", "results": results}

    # Large batch: run in background, return immediately
    async def _scan_bg(syms):
        ok, fail = 0, 0
        for sym in syms:
            try:
                await run_scanner_for_symbol(sym)
                ok += 1
            except Exception:
                fail += 1
        print(f"Background scan done: {ok} ok, {fail} failed")

    asyncio.create_task(_scan_bg(sym_list))
    return {"message": f"Scanning {len(sym_list)} stocks in background", "note": "Check DB for results"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", 8000)))
