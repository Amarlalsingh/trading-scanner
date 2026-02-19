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
    """Get ALL symbols from EOD2 daily folder."""
    from app.ingest import EOD2_DAILY_DIR
    import os
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
    if not os.path.isdir(eod2_dir):
        # Fallback to watchlist
        from app.supabase_client import get_supabase_client
        sb = get_supabase_client()
        r = sb.table('watchlist').select('symbol').execute()
        return [row['symbol'] for row in r.data] if r.data else []
    SKIP = ('NIFTY', 'NIF100', 'NIF50', 'NEXT50', 'NEXT30')
    SKIP_SUFFIXES = ('ETF', 'BEES', 'IETF', 'BETF')
    SKIP_CONTAINS = ('LIQUID', 'GOLDETF', 'SILVRETF', 'SILVETF')
    symbols = []
    for f in sorted(os.listdir(eod2_dir)):
        if f.lower().endswith('.csv'):
            sym = os.path.splitext(f)[0].upper()
            if any(sym.startswith(p) for p in SKIP) or any(sym.endswith(p) for p in SKIP_SUFFIXES) or any(p in sym for p in SKIP_CONTAINS) or ' ' in sym or '(' in sym:
                continue
            symbols.append(sym)
    return symbols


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

    # Verify EOD2 data is reasonably fresh (within last 3 days to handle weekends/holidays)
    from app.ingest import EOD2_DAILY_DIR
    from datetime import date, timedelta
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
    test_file = os.path.join(eod2_dir, "bse.csv")
    if os.path.isfile(test_file):
        import pandas as pd
        last_line = pd.read_csv(test_file, usecols=[0]).iloc[-1, 0]
        last_date = pd.to_datetime(last_line).date()
        cutoff = date.today() - timedelta(days=3)
        if last_date < cutoff:
            logger.warning("EOD2 data is stale (%s, cutoff %s) — skipping ingest & scanner", last_date, cutoff)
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
    from app.ingest import EOD2_DAILY_DIR

    ok, failed = 0, 0
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
    for symbol in symbols:
        try:
            # Use local CSV if available (much faster than Supabase API)
            csv_path = os.path.join(eod2_dir, f"{symbol.lower()}.csv")
            if not os.path.isfile(csv_path):
                csv_path = os.path.join(eod2_dir, f"{symbol}.csv")
            local = csv_path if os.path.isfile(csv_path) else None
            asyncio.run(run_scanner_for_symbol(symbol, local_csv=local))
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
