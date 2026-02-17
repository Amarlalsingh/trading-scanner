#!/usr/bin/env python3
"""Precompute sector performance and relative strength, store in Supabase.

Run after daily ingest so EOD2 data is fresh.
"""
import logging
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("refresh_market")


def main():
    from app.supabase_client import get_supabase_client
    from app.market_data import get_sector_performance, get_relative_strength
    sb = get_supabase_client()

    # 1. Sector performance
    sectors = get_sector_performance()
    if sectors:
        # Store as JSON rows
        rows = [{'sector': s['sector'], 'data': s} for s in sectors]
        sb.table('market_cache').upsert(rows, on_conflict='sector').execute()
        logger.info("Stored %d sectors", len(sectors))

    # 2. Relative strength for watchlist
    wl = sb.table('watchlist').select('symbol').execute()
    symbols = [r['symbol'] for r in wl.data] if wl.data else []
    if symbols:
        strength = get_relative_strength(symbols)
        for s in strength:
            s['_type'] = 'strength'
        rows = [{'sector': f"_rs_{s['symbol']}", 'data': s} for s in strength]
        sb.table('market_cache').upsert(rows, on_conflict='sector').execute()
        logger.info("Stored %d strength entries", len(strength))


if __name__ == "__main__":
    main()
