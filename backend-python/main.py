from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
import os

load_dotenv()

from app.supabase_client import get_supabase_client
from app.trading_universe import get_derivatives_universe

app = FastAPI(title="Trading Scanner API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

def sb():
    return get_supabase_client()


def _watchlist_symbols() -> list[str]:
    r = sb().table("watchlist").select("symbol").is_("user_id", "null").execute()
    return [row["symbol"] for row in (r.data or [])]


def _resolve_symbols(symbols: str = "", universe: str = "watchlist") -> list[str]:
    explicit = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if explicit:
        return explicit
    if universe == "derivatives":
        return get_derivatives_universe()
    return _watchlist_symbols()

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
    from app.supabase_client import get_candles_for_symbol
    candles = get_candles_for_symbol(symbol.upper(), days=days)
    if not candles:
        raise HTTPException(404, f"No data for {symbol}")
    return [{"time": c["ts"], "open": c["open"], "high": c["high"],
             "low": c["low"], "close": c["close"], "volume": c["volume"]}
            for c in candles]


@app.get("/api/quote/{symbol}")
async def get_quote(symbol: str):
    r = sb().table("prices").select("*").eq("symbol", symbol.upper()).limit(1).execute()
    if not r.data:
        raise HTTPException(404, f"No data for {symbol}")
    p = r.data[0]
    change = p["close"] - p["prev_close"] if p.get("prev_close") else 0
    pct = (change / p["prev_close"] * 100) if p.get("prev_close") else 0
    return {
        "symbol": symbol.upper(), "date": p.get("ts"),
        "price": p["close"],
        "change": round(change, 2), "change_pct": round(pct, 2),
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
async def get_strength(universe: str = "watchlist"):
    """Relative strength: stocks outperforming Nifty 50."""
    from app.market_data import get_relative_strength
    symbols = _resolve_symbols(universe=universe)
    return get_relative_strength(symbols)

@app.get("/api/surfers")
async def get_surfers(universe: str = "watchlist"):
    """Surfer stocks: riding above key EMAs."""
    from app.surfer import detect_surfers
    from app.supabase_client import get_candles_for_symbol
    import pandas as pd
    results = []
    symbols = _resolve_symbols(universe=universe)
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
async def refresh_results(universe: str = "watchlist"):
    """Fetch latest result calendar from BSE and cache it."""
    symbols = _resolve_symbols(universe=universe)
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
async def get_news(days_back: int = 0, universe: str = "watchlist"):
    """Fetch BSE news, result calendar, and actions for watchlist stocks."""
    symbols = _resolve_symbols(universe=universe)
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

@app.post("/api/run_scanner")
async def run_scanner(symbols: str = "", limit: int = 0, universe: str = "watchlist"):
    import asyncio
    sym_list = _resolve_symbols(symbols=symbols, universe=universe)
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
        from app.scanner import flush_batches
        ok, fail = 0, 0
        for sym in syms:
            try:
                await run_scanner_for_symbol(sym)
                ok += 1
            except Exception:
                fail += 1
        try:
            flush_batches()
        except Exception:
            pass
        print(f"Background scan done: {ok} ok, {fail} failed")

    asyncio.create_task(_scan_bg(sym_list))
    return {"message": f"Scanning {len(sym_list)} stocks in background", "note": "Check DB for results"}


@app.post("/api/load_derivatives_universe")
async def load_derivatives_universe(replace: bool = True):
    symbols = get_derivatives_universe()
    if not symbols:
        raise HTTPException(500, "Configured derivatives universe is empty")

    watchlist = sb().table("watchlist")
    if replace:
        watchlist.delete().is_("user_id", "null").execute()

    rows = [{"symbol": sym, "user_id": None} for sym in symbols]
    for i in range(0, len(rows), 500):
        watchlist.upsert(rows[i:i + 500], on_conflict="symbol").execute()

    return {"message": f"Loaded {len(symbols)} derivatives symbols into watchlist", "count": len(symbols)}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", 8000)))
