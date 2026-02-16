#!/usr/bin/env python3
"""Daily runner: ingest EOD2 data then run scanner insights.

Usage:
  python3 backend-python/scripts/daily_run.py
  python3 backend-python/scripts/daily_run.py --limit 50
  python3 backend-python/scripts/daily_run.py --skip-eod2-sync --symbols RELIANCE TCS
"""
import argparse
import asyncio
import logging
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

from app.supabase_client import get_supabase_client

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("daily_run")


def get_all_symbols():
    """Get symbols from watchlist in Supabase (not all EOD2 files)."""
    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()
    r = sb.table('watchlist').select('symbol').execute()
    return [row['symbol'] for row in r.data] if r.data else []


def main():
    parser = argparse.ArgumentParser(description="Daily ingest + scan")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--symbols", nargs="+")
    parser.add_argument("--skip-eod2-sync", action="store_true")
    parser.add_argument("--skip-scanner", action="store_true")
    args = parser.parse_args()

    # Step 1: Sync EOD2 + ingest to Supabase
    from scripts.sync import run_eod2_sync
    if not args.skip_eod2_sync:
        run_eod2_sync()

    # Verify today's data exists before ingesting
    from app.ingest import EOD2_DAILY_DIR
    from datetime import date
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
    test_file = os.path.join(eod2_dir, "bse.csv")
    if os.path.isfile(test_file):
        import pandas as pd
        last_line = pd.read_csv(test_file, usecols=[0]).iloc[-1, 0]
        last_date = str(pd.to_datetime(last_line).date())
        today = date.today().isoformat()
        if last_date < today:
            logger.warning("EOD2 data is stale (%s, expected %s) — skipping ingest & scanner", last_date, today)
            return

    from app.ingest import ingest_daily_data
    ingest_daily_data(symbols=args.symbols, limit=args.limit)

    # Step 2: Run scanner on ingested symbols
    if args.skip_scanner:
        return

    symbols = args.symbols or get_all_symbols()
    if args.limit:
        symbols = symbols[: args.limit]

    from app.scanner import run_scanner_for_symbol

    ok, failed = 0, 0
    for symbol in symbols:
        try:
            asyncio.run(run_scanner_for_symbol(symbol))
            ok += 1
        except Exception:
            logger.exception("Scanner failed: %s", symbol)
            failed += 1

    logger.info("Scanner done: %d ok, %d failed", ok, failed)

    # Step 3: Send WhatsApp digest
    try:
        sb = get_supabase_client()
        today = __import__('datetime').date.today().isoformat()
        r = sb.table('signals').select('*').eq('detected_on', today).order('confidence', desc=True).limit(20).execute()
        signals = r.data or []

        # Fetch news for watchlist
        wl = sb.table('watchlist').select('symbol').execute()
        wl_symbols = [row['symbol'] for row in wl.data] if wl.data else []

        news = {}
        if wl_symbols:
            from app.news import fetch_news_for_symbols
            news = fetch_news_for_symbols(wl_symbols)

        from app.notify import send_daily_digest
        if send_daily_digest(signals, news):
            logger.info("WhatsApp digest sent")
        else:
            logger.info("WhatsApp digest skipped (no data or not configured)")
    except Exception:
        logger.exception("WhatsApp notification failed")


if __name__ == "__main__":
    main()
