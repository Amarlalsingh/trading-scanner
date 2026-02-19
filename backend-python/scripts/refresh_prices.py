#!/usr/bin/env python3
"""Refresh prices table with today + yesterday close from R2 adjusted CSVs."""
import logging
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, '.env'))

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger('refresh_prices')


def main():
    import pandas as pd
    from app.ingest import EOD2_DAILY_DIR, _read_eod2_csv, _adjust_splits
    from app.supabase_client import get_supabase_client

    sb = get_supabase_client()
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)

    SKIP_SUFFIXES = ('ETF', 'BEES', 'IETF', 'BETF', 'CASE', 'BETA')
    SKIP_CONTAINS = ('LIQUID', 'NIFTY', 'SENSEX', 'BBETF', 'BSLSEN')
    SKIP_PREFIXES = ('NIFTY', 'NIF100', 'NIF50', 'NEXT50', 'NEXT30')

    # Try to read from R2 first (adjusted data), fall back to EOD2 with adjustment
    rows = []
    for fname in sorted(os.listdir(eod2_dir)):
        if not fname.lower().endswith('.csv'):
            continue
        sym = os.path.splitext(fname)[0].upper()
        if (any(sym.endswith(x) for x in SKIP_SUFFIXES) or
                any(x in sym for x in SKIP_CONTAINS) or
                any(sym.startswith(x) for x in SKIP_PREFIXES)):
            continue

        try:
            # Read and split-adjust to get accurate close values
            df = _read_eod2_csv(os.path.join(eod2_dir, fname))
            if len(df) < 1:
                continue
            df = _adjust_splits(df, sym)
            df = df.sort_values('date')
            last = df.tail(2)
            close = float(last['close'].iloc[-1])
            prev_close = float(last['close'].iloc[-2]) if len(last) >= 2 else close
            ts = str(last['date'].iloc[-1])
            rows.append({'symbol': sym, 'close': close, 'prev_close': prev_close, 'ts': ts})
        except Exception:
            continue

    logger.info('Upserting %d prices...', len(rows))
    for i in range(0, len(rows), 500):
        sb.table('prices').upsert(rows[i:i+500], on_conflict='symbol').execute()

    logger.info('Done: %d prices stored', len(rows))


if __name__ == '__main__':
    main()
