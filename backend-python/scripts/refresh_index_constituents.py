#!/usr/bin/env python3
"""Fetch Nifty sector index constituents from NSE and store in market_cache.

Stored as _index_{name} keys so the frontend can look up which stocks
belong to each Nifty sector index (PSU Bank, Private Bank, etc).
"""
import logging
import os
import sys
import time

import httpx

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("indices")

INDICES = [
    'NIFTY PSU BANK', 'NIFTY PRIVATE BANK', 'NIFTY BANK',
    'NIFTY IT', 'NIFTY PHARMA', 'NIFTY AUTO', 'NIFTY METAL',
    'NIFTY ENERGY', 'NIFTY FMCG', 'NIFTY REALTY', 'NIFTY MEDIA',
    'NIFTY FINANCIAL SERVICES', 'NIFTY CONSUMER DURABLES',
    'NIFTY HEALTHCARE INDEX', 'NIFTY INFRASTRUCTURE',
    'NIFTY MIDCAP 100', 'NIFTY MIDCAP 150',
]

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Gecko/20100101 Firefox/133.0',
    'Accept': 'application/json',
    'Referer': 'https://www.nse-india.com/',
}


def main():
    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()

    rows = []
    with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=15) as c:
        c.get('https://www.nseindia.com', timeout=10)  # get cookies
        for idx in INDICES:
            try:
                r = c.get(f'https://www.nseindia.com/api/equity-stockIndices?index={idx}', timeout=10)
                if r.status_code != 200:
                    logger.warning("%s: HTTP %d", idx, r.status_code)
                    continue
                stocks = [d['symbol'] for d in r.json().get('data', []) if d.get('symbol') != idx]
                short = idx.replace('NIFTY ', '').replace(' INDEX', '')
                rows.append({'sector': f'_index_{short}', 'data': stocks})
                logger.info("%s: %d stocks", short, len(stocks))
                time.sleep(0.5)
            except Exception:
                logger.exception("Failed: %s", idx)

    if rows:
        sb.table('market_cache').upsert(rows, on_conflict='sector').execute()
        logger.info("Stored %d index constituent lists", len(rows))


if __name__ == "__main__":
    main()
