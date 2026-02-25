#!/usr/bin/env python3
"""Fetch market cap + PE from Yahoo Finance for all stocks, store in Supabase fundamentals table."""
import logging
import os
import sys
import httpx

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("refresh_fundamentals_yf")

YAHOO_URL = "https://query1.finance.yahoo.com/v7/finance/quote"
HEADERS = {"User-Agent": "Mozilla/5.0"}


def fetch_batch(symbols: list[str]) -> list[dict]:
    """Fetch quotes for up to 50 symbols from Yahoo Finance."""
    tickers = ",".join(s + ".NS" for s in symbols)
    try:
        r = httpx.get(YAHOO_URL, params={"symbols": tickers}, headers=HEADERS, timeout=15)
        results = r.json().get("quoteResponse", {}).get("result", [])
        rows = []
        for q in results:
            sym = q.get("symbol", "").replace(".NS", "").replace(".BO", "")
            if not sym:
                continue
            mcap = q.get("marketCap")
            pe = q.get("trailingPE")
            rows.append({
                "symbol": sym,
                "market_cap": int(mcap) if mcap else None,
                "pe_ratio": round(pe, 2) if pe else None,
                "eps": round(q["epsTrailingTwelveMonths"], 2) if q.get("epsTrailingTwelveMonths") else None,
                "sector": q.get("sector"),
                "industry": q.get("industry"),
            })
        return rows
    except Exception as e:
        logger.warning("Batch fetch failed: %s", e)
        return []


def get_relevant_symbols():
    """Get watchlist + stocks with active signals — not all 3000."""
    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()
    syms = set()
    wl = sb.table('watchlist').select('symbol').execute()
    if wl.data:
        syms.update(r['symbol'] for r in wl.data)
    sigs = sb.table('signals').select('symbol').execute()
    if sigs.data:
        syms.update(r['symbol'] for r in sigs.data)
    return sorted(syms)


def main():
    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()

    symbols = get_relevant_symbols()
    logger.info("Fetching fundamentals for %d relevant symbols", len(symbols))

    all_rows = []
    for i in range(0, len(symbols), 50):
        batch = symbols[i:i + 50]
        rows = fetch_batch(batch)
        all_rows.extend(rows)
        if (i // 50) % 10 == 0:
            logger.info("Progress: %d/%d", i + len(batch), len(symbols))

    # Upsert to Supabase — but don't overwrite market_cap from NSE (more accurate)
    existing = {}
    try:
        r = sb.table("fundamentals").select("symbol,market_cap").execute()
        existing = {row['symbol']: row.get('market_cap') for row in (r.data or [])}
    except Exception:
        pass

    ok = 0
    for i in range(0, len(all_rows), 500):
        chunk = all_rows[i:i + 500]
        for row in chunk:
            if existing.get(row['symbol']):
                row.pop('market_cap', None)
        sb.table("fundamentals").upsert(chunk, on_conflict="symbol").execute()
        ok += len(chunk)

    logger.info("Done: %d fundamentals stored", ok)


if __name__ == "__main__":
    main()
