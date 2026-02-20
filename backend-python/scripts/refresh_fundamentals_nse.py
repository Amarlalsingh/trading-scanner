#!/usr/bin/env python3
"""Fetch fundamentals from NSE for watchlist + signal stocks.

Data: market_cap, pe_ratio, sector, industry, 52W high/low.
NSE rate limit: ~1-2 req/sec with session cookies. ~250 stocks in ~5 min.
"""
import logging
import os
import sys
import time

import requests

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("refresh_fundamentals")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}


def get_relevant_symbols():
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


def create_session():
    s = requests.Session()
    s.headers.update(HEADERS)
    s.get("https://www.nseindia.com/", timeout=5)
    return s


def fetch_nse_quote(session, symbol):
    """Fetch quote + trade info from NSE for one symbol."""
    try:
        r = session.get(
            f"https://www.nseindia.com/api/quote-equity?symbol={symbol}",
            timeout=5,
        )
        if r.status_code != 200:
            return None
        d = r.json()
        meta = d.get("metadata", {})
        pi = d.get("priceInfo", {})
        ind = d.get("industryInfo", {})
        whl = pi.get("weekHighLow", {})

        # Market cap from trade_info endpoint
        mkt_cap = None
        try:
            r2 = session.get(
                f"https://www.nseindia.com/api/quote-equity?symbol={symbol}&section=trade_info",
                timeout=5,
            )
            if r2.status_code == 200:
                ti = r2.json().get("marketDeptOrderBook", {}).get("tradeInfo", {})
                mkt_cap = ti.get("totalMarketCap")
                if mkt_cap:
                    mkt_cap = round(float(mkt_cap) * 1e5)  # Cr to actual value
        except Exception:
            pass

        pe = meta.get("pdSymbolPe")
        return {
            "symbol": symbol,
            "market_cap": mkt_cap,
            "pe_ratio": round(float(pe), 2) if pe else None,
            "sector": ind.get("sector"),
            "industry": ind.get("basicIndustry"),
        }
    except Exception as e:
        logger.debug(f"{symbol}: {e}")
        return None


def main():
    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()

    symbols = get_relevant_symbols()
    logger.info("Fetching NSE fundamentals for %d symbols", len(symbols))

    session = create_session()
    all_rows = []
    for i, sym in enumerate(symbols):
        row = fetch_nse_quote(session, sym)
        if row:
            all_rows.append(row)

        # Upsert every 25 symbols so partial runs still save data
        if len(all_rows) >= 25:
            sb.table("fundamentals").upsert(all_rows, on_conflict="symbol").execute()
            logger.info("Saved %d rows (progress: %d/%d)", len(all_rows), i + 1, len(symbols))
            all_rows = []

        # Rate limit: refresh session every 50 requests
        if (i + 1) % 50 == 0:
            session = create_session()
            time.sleep(2)
        else:
            time.sleep(1)

    # Save remaining
    if all_rows:
        sb.table("fundamentals").upsert(all_rows, on_conflict="symbol").execute()

    r = sb.table("fundamentals").select("symbol", count="exact").execute()
    logger.info("Done: %d total fundamentals in DB", r.count)


if __name__ == "__main__":
    main()
