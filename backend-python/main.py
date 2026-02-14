from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
import os, csv, io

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
    return {"status": "running", "version": "2.0"}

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
    # Return oldest-first for charting, rename ts→time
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

# ── Stocks list with scores ────────────────────────────

@app.get("/api/stocks")
async def list_stocks(limit: int = 50):
    r = sb().table("screened_stocks") \
        .select("symbol, exchange, meta, stock_daily_scores(combined_score, date), fundamentals(market_cap, pe_ratio, sector)") \
        .limit(limit).execute()
    return r.data or []

# ── Insights for a symbol ──────────────────────────────

@app.get("/api/insights/{symbol}")
async def get_insights(symbol: str):
    r = sb().table("insights") \
        .select("*, insight_types(code, name, category)") \
        .eq("symbol", symbol.upper()) \
        .order("detected_on", desc=True).limit(50).execute()
    return r.data or []

# ── Admin: Upload screened stocks CSV ──────────────────

@app.post("/api/upload-screened")
async def upload_screened(file: UploadFile = File(...)):
    content = (await file.read()).decode("utf-8")
    reader = csv.DictReader(io.StringIO(content))
    rows = []
    for row in reader:
        sym = (row.get("Symbol") or row.get("symbol") or "").strip().upper()
        if sym:
            rows.append({"symbol": sym, "exchange": "NSE"})
    if not rows:
        raise HTTPException(400, "No symbols found in CSV")
    sb().table("screened_stocks").upsert(rows).execute()
    return {"message": f"Upserted {len(rows)} stocks"}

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
async def run_scanner(symbols: str = "", limit: int = 0):
    import asyncio
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not sym_list:
        r = sb().table("screened_stocks").select("symbol").execute()
        sym_list = [row["symbol"] for row in r.data]
    if limit:
        sym_list = sym_list[:limit]

    from app.scanner import run_insights_for_symbol

    # If small batch, run synchronously
    if len(sym_list) <= 20:
        results = {}
        for sym in sym_list:
            try:
                await run_insights_for_symbol(sym)
                results[sym] = "ok"
            except Exception as e:
                results[sym] = str(e)
        return {"message": f"Scanned {len(sym_list)} stocks", "results": results}

    # Large batch: run in background, return immediately
    async def _scan_bg(syms):
        ok, fail = 0, 0
        for sym in syms:
            try:
                await run_insights_for_symbol(sym)
                ok += 1
            except Exception:
                fail += 1
        print(f"Background scan done: {ok} ok, {fail} failed")

    asyncio.create_task(_scan_bg(sym_list))
    return {"message": f"Scanning {len(sym_list)} stocks in background", "note": "Check DB for results"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", 8000)))
