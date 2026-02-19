#!/usr/bin/env python3
"""Refresh index prices: read all available EOD2 index files → upsert into Supabase indices table."""
import logging
import os
import sys
from glob import glob

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("refresh_indices")

# Major indices to track
TRACKED_INDICES = [
    'Nifty 50', 'Nifty Bank', 'Nifty IT', 'Nifty Pharma', 'Nifty Auto',
    'Nifty Metal', 'Nifty FMCG', 'Nifty Energy', 'Nifty Realty',
    'Nifty Infrastructure', 'Nifty Financial Services', 'Nifty Next 50',
    'Nifty 500', 'NIFTY Midcap 100', 'NIFTY Smallcap 100', 'India VIX',
]


def main():
    import pandas as pd
    from app.supabase_client import get_supabase_client

    eod2_root = os.environ.get('EOD2_DAILY_DIR', '')
    if eod2_root:
        idx_base = os.path.abspath(os.path.join(eod2_root, '..', '..', 'nseIndices'))
    else:
        idx_base = os.path.abspath(os.path.join(ROOT, '..', 'eod2', 'src', 'nseIndices'))

    if not os.path.isdir(idx_base):
        logger.error("Index dir not found: %s", idx_base)
        return

    # Collect all index files across all years
    all_files = []
    for year_dir in sorted(os.listdir(idx_base)):
        year_path = os.path.join(idx_base, year_dir)
        if os.path.isdir(year_path):
            all_files.extend(sorted(glob(os.path.join(year_path, 'ind_close_all_*.csv'))))

    logger.info("Found %d index files across all years", len(all_files))

    # Parse all files into rows
    tracked_set = {n.lower() for n in TRACKED_INDICES}
    rows = []
    seen = set()

    for fpath in all_files:
        try:
            df = pd.read_csv(fpath)
            df.columns = [c.strip() for c in df.columns]
            for _, r in df.iterrows():
                name = str(r.get('Index Name', '')).strip()
                if name.lower() not in tracked_set:
                    continue
                date_str = str(r.get('Index Date', '')).strip()
                try:
                    dt = pd.to_datetime(date_str, dayfirst=True).date().isoformat()
                except Exception:
                    continue
                close = r.get('Closing Index Value')
                try:
                    close = float(close)
                except (ValueError, TypeError):
                    continue

                key = (name, dt)
                if key in seen:
                    continue
                seen.add(key)

                rows.append({
                    'name': name,
                    'date': dt,
                    'open': float(r.get('Open Index Value', 0) or 0),
                    'high': float(r.get('High Index Value', 0) or 0),
                    'low': float(r.get('Low Index Value', 0) or 0),
                    'close': close,
                })
        except Exception:
            continue

    logger.info("Parsed %d index data points for %d indices", len(rows), len(tracked_set))

    if not rows:
        return

    sb = get_supabase_client()
    # Upsert in batches
    for i in range(0, len(rows), 500):
        sb.table('indices').upsert(rows[i:i+500], on_conflict='name,date').execute()

    logger.info("Done: %d index rows upserted", len(rows))


if __name__ == '__main__':
    main()
