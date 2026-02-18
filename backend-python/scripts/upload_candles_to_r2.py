#!/usr/bin/env python3
"""One-time bulk upload of all EOD2 CSVs to Cloudflare R2.

Usage:
  python3 backend-python/scripts/upload_candles_to_r2.py
  python3 backend-python/scripts/upload_candles_to_r2.py --limit 100  # test with 100 first
"""
import argparse
import logging
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, '.env'))

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger('upload_r2')

from app.ingest import EOD2_DAILY_DIR
from app.r2_storage import upload_csv, ACCESS_KEY


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int)
    parser.add_argument('--workers', type=int, default=10)
    args = parser.parse_args()

    if not ACCESS_KEY:
        logger.error('R2_ACCESS_KEY_ID not set in .env')
        sys.exit(1)

    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
    files = [(os.path.splitext(f)[0].upper(), os.path.join(eod2_dir, f))
             for f in sorted(os.listdir(eod2_dir)) if f.lower().endswith('.csv')]

    if args.limit:
        files = files[:args.limit]

    logger.info('Uploading %d CSVs to R2 with %d workers...', len(files), args.workers)

    ok = failed = 0
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futures = {ex.submit(upload_csv, sym, path): sym for sym, path in files}
        for i, future in enumerate(as_completed(futures), 1):
            sym = futures[future]
            if future.result():
                ok += 1
            else:
                failed += 1
                logger.warning('Failed: %s', sym)
            if i % 500 == 0:
                logger.info('Progress: %d/%d (ok=%d failed=%d)', i, len(files), ok, failed)

    logger.info('Done: %d uploaded, %d failed', ok, failed)


if __name__ == '__main__':
    main()
