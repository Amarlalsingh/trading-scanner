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

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("daily_run")


def get_all_symbols():
    """Get symbols from EOD2 daily folder."""
    from app.ingest import EOD2_DAILY_DIR
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
    if not os.path.isdir(eod2_dir):
        return []
    return [os.path.splitext(f)[0] for f in sorted(os.listdir(eod2_dir)) if f.endswith(".csv")]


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

    from app.ingest import ingest_daily_data
    ingest_daily_data(symbols=args.symbols, limit=args.limit)

    # Step 2: Run scanner on ingested symbols
    if args.skip_scanner:
        return

    symbols = args.symbols or get_all_symbols()
    if args.limit:
        symbols = symbols[: args.limit]

    from app.scanner import run_insights_for_symbol

    ok, failed = 0, 0
    for symbol in symbols:
        try:
            asyncio.run(run_insights_for_symbol(symbol))
            ok += 1
        except Exception:
            logger.exception("Scanner failed: %s", symbol)
            failed += 1

    logger.info("Scanner done: %d ok, %d failed", ok, failed)


if __name__ == "__main__":
    main()
