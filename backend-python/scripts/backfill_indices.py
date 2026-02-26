#!/usr/bin/env python3
"""One-time backfill: fetch 1+ year of historical index data from Yahoo Finance → Supabase indices table.

Run once to seed history. After that, daily refresh_indices.py keeps it current.
"""
import logging
import os
import sys
from datetime import datetime, timedelta

import httpx

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("backfill_indices")

YAHOO_INDEX_MAP = {
    'Nifty 50': '^NSEI',
    'Nifty Bank': '^NSEBANK',
    'Nifty IT': '^CNXIT',
    'Nifty Metal': '^CNXMETAL',
    'Nifty Pharma': '^CNXPHARMA',
    'Nifty Auto': '^CNXAUTO',
    'Nifty FMCG': '^CNXFMCG',
    'Nifty Energy': '^CNXENERGY',
    'Nifty Realty': '^CNXREALTY',
    'Nifty Infrastructure': '^CNXINFRA',
    'Nifty Financial Services': 'NIFTY_FIN_SERVICE.NS',
    'Nifty Next 50': '^NSMIDCP',
    'Nifty 500': '^CRSLDX',
    'NIFTY Midcap 100': 'NIFTY_MIDCAP_100.NS',
    'NIFTY Smallcap 100': '^CNXSC',
    'India VIX': '^INDIAVIX',
}


def fetch_yahoo_index(yahoo_symbol: str, days: int = 400) -> list[dict]:
    end = int(datetime.now().timestamp())
    start = int((datetime.now() - timedelta(days=days)).timestamp())
    url = f'https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol}?period1={start}&period2={end}&interval=1d'
    r = httpx.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
    if r.status_code != 200:
        return []
    result = r.json()['chart']['result'][0]
    ts = result['timestamp']
    q = result['indicators']['quote'][0]
    rows = []
    for i in range(len(ts)):
        if q['close'][i] is None:
            continue
        rows.append({
            'date': datetime.fromtimestamp(ts[i]).strftime('%Y-%m-%d'),
            'open': round(q['open'][i] or 0, 2),
            'high': round(q['high'][i] or 0, 2),
            'low': round(q['low'][i] or 0, 2),
            'close': round(q['close'][i], 2),
        })
    return rows


def main():
    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()

    total = 0
    for name, yahoo_sym in YAHOO_INDEX_MAP.items():
        try:
            rows = fetch_yahoo_index(yahoo_sym)
            if not rows:
                logger.warning("%s (%s): no data", name, yahoo_sym)
                continue
            db_rows = [{'name': name, **r} for r in rows]
            for i in range(0, len(db_rows), 500):
                sb.table('indices').upsert(db_rows[i:i+500], on_conflict='name,date').execute()
            total += len(rows)
            logger.info("%s: %d days (%s to %s)", name, len(rows), rows[0]['date'], rows[-1]['date'])
        except Exception:
            logger.exception("Failed: %s", name)

    logger.info("Done: %d total data points backfilled", total)


if __name__ == "__main__":
    main()
