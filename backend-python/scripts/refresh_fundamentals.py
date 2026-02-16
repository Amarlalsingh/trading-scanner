#!/usr/bin/env python3
"""Refresh fundamentals from MoneyControl.

Daily: watchlist stocks only (~60)
Weekly (Saturday): all stocks with signals

Usage:
  python scripts/refresh_fundamentals.py              # watchlist only
  python scripts/refresh_fundamentals.py --all        # all signal stocks
"""
import argparse
import logging
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("refresh_fundamentals")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all", action="store_true", help="Fetch for all stocks with signals (weekly)")
    args = parser.parse_args()

    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()

    if args.all:
        # All stocks that have signals
        r = sb.table('signals').select('symbol').execute()
        symbols = list({row['symbol'] for row in r.data})
        logger.info(f"Fetching fundamentals for {len(symbols)} signal stocks")
    else:
        # Watchlist only
        r = sb.table('watchlist').select('symbol').execute()
        symbols = [row['symbol'] for row in r.data]
        logger.info(f"Fetching fundamentals for {len(symbols)} watchlist stocks")

    from app.fundamentals import fetch_fundamentals
    results = fetch_fundamentals(symbols)

    if results:
        rows = []
        for r in results:
            row = {'symbol': r['symbol']}
            if r.get('market_cap'): row['market_cap'] = r['market_cap']
            if r.get('pe_ratio'): row['pe_ratio'] = r['pe_ratio']
            if r.get('pb_ratio'): row['pb_ratio'] = r['pb_ratio']
            if r.get('eps'): row['eps'] = r['eps']
            if r.get('sector'): row['sector'] = r['sector']
            if r.get('industry'): row['industry'] = r['industry']
            if r.get('face_value'): row['face_value'] = r['face_value']
            rows.append(row)

        for i in range(0, len(rows), 50):
            sb.table('fundamentals').upsert(rows[i:i+50]).execute()

        logger.info(f"Upserted {len(rows)} fundamentals")
    else:
        logger.warning("No fundamentals fetched")


if __name__ == "__main__":
    main()
