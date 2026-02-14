#!/usr/bin/env python3
"""Sync script: update EOD2 data then ingest into Supabase.

Usage:
  python3 backend-python/scripts/sync.py                  # incremental update
  python3 backend-python/scripts/sync.py --full            # full backfill
  python3 backend-python/scripts/sync.py --limit 10        # test with 10 stocks
  python3 backend-python/scripts/sync.py --skip-eod2-sync  # skip EOD2 init.py, just ingest
  python3 backend-python/scripts/sync.py --symbols RELIANCE TCS INFY
"""
import argparse
import logging
import os
import subprocess
import sys

# Ensure backend-python is on sys.path
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# Load .env
from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("sync")

EOD2_ROOT = os.path.abspath(os.path.join(ROOT, "..", "eod2"))


def run_eod2_sync():
    """Run EOD2's init.py to download latest NSE data."""
    init_py = os.path.join(EOD2_ROOT, "src", "init.py")
    if not os.path.isfile(init_py):
        logger.error("EOD2 not found at %s", EOD2_ROOT)
        logger.error("Run: git clone --recurse-submodules https://github.com/BennyThadikaran/eod2.git %s", EOD2_ROOT)
        return False

    logger.info("Running EOD2 init.py to fetch latest NSE data...")
    result = subprocess.run(
        [sys.executable, init_py],
        cwd=os.path.join(EOD2_ROOT, "src"),
        capture_output=True, text=True
    )
    logger.info("EOD2 stdout:\n%s", result.stdout)
    if result.returncode != 0:
        logger.error("EOD2 stderr:\n%s", result.stderr)
        return False
    return True


def main():
    parser = argparse.ArgumentParser(description="Sync EOD2 data → Supabase")
    parser.add_argument("--full", action="store_true", help="Full backfill (ignore last stored date)")
    parser.add_argument("--limit", type=int, help="Limit number of symbols")
    parser.add_argument("--symbols", nargs="+", help="Specific symbols to ingest")
    parser.add_argument("--skip-eod2-sync", action="store_true", help="Skip running EOD2 init.py")
    args = parser.parse_args()

    # Step 1: Update EOD2 CSVs
    if not args.skip_eod2_sync:
        if not run_eod2_sync():
            logger.warning("EOD2 sync failed, proceeding with existing data...")

    # Step 2: Ingest into Supabase
    from app.ingest import ingest_daily_data
    ingest_daily_data(symbols=args.symbols, full=args.full, limit=args.limit)


if __name__ == "__main__":
    main()
