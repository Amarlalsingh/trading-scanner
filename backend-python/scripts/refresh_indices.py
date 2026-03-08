#!/usr/bin/env python3
"""Refresh index data: EOD2 index files → Supabase indices table + R2 CSVs."""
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

TRACKED_INDICES = [
    'Nifty 50', 'Nifty Bank', 'Nifty IT', 'Nifty Pharma', 'Nifty Auto',
    'Nifty Metal', 'Nifty FMCG', 'Nifty Energy', 'Nifty Realty',
    'Nifty Infrastructure', 'Nifty Financial Services', 'Nifty Next 50',
    'Nifty 500', 'NIFTY Midcap 100', 'NIFTY Smallcap 100', 'India VIX',
]


def _index_to_r2_key(name: str) -> str:
    """Convert index name to R2 key: 'Nifty 50' → 'indices/nifty-50.csv'"""
    return 'indices/' + name.lower().replace(' ', '-') + '.csv'


def refresh_indices():
    """Parse EOD2 index files → upsert to Supabase + upload CSVs to R2."""
    import pandas as pd
    from app.supabase_client import get_supabase_client

    eod2_daily = os.environ.get('EOD2_DAILY_DIR', '')
    if eod2_daily:
        idx_base = os.path.abspath(os.path.join(eod2_daily, '..', '..', 'nseIndices'))
    else:
        idx_base = os.path.abspath(os.path.join(ROOT, '..', 'eod2', 'src', 'nseIndices'))

    if not os.path.isdir(idx_base):
        logger.warning("Index dir not found: %s", idx_base)
        return

    # Collect all index files across all years
    all_files = []
    for year_dir in sorted(os.listdir(idx_base)):
        year_path = os.path.join(idx_base, year_dir)
        if os.path.isdir(year_path):
            all_files.extend(sorted(glob(os.path.join(year_path, 'ind_close_all_*.csv'))))

    logger.info("Found %d index files", len(all_files))

    tracked_set = {n.lower() for n in TRACKED_INDICES}
    # Collect per-index data for R2 upload
    index_data = {n: [] for n in TRACKED_INDICES}
    db_rows = []
    seen = set()

    for fpath in all_files:
        try:
            df = pd.read_csv(fpath)
            df.columns = [c.strip() for c in df.columns]
            for _, r in df.iterrows():
                name = str(r.get('Index Name', '')).strip()
                if name.lower() not in tracked_set:
                    continue
                try:
                    dt = pd.to_datetime(str(r['Index Date']).strip(), dayfirst=True).date()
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

                row = {
                    'date': dt.isoformat(),
                    'open': float(r.get('Open Index Value', 0) or 0),
                    'high': float(r.get('High Index Value', 0) or 0),
                    'low': float(r.get('Low Index Value', 0) or 0),
                    'close': close,
                }
                db_rows.append({'name': name, **row})
                index_data[name].append(row)
        except Exception:
            continue

    logger.info("Parsed %d index data points", len(db_rows))
    if not db_rows:
        return

    # Upsert to Supabase indices table
    sb = get_supabase_client()
    for i in range(0, len(db_rows), 500):
        sb.table('indices').upsert(db_rows[i:i+500], on_conflict='name,date').execute()
    logger.info("Supabase indices: %d rows upserted", len(db_rows))

    # Also store latest close/prev_close in prices table (for fast frontend loading)
    price_rows = []
    for name, rows in index_data.items():
        if len(rows) < 1:
            continue
        sorted_rows = sorted(rows, key=lambda r: r['date'])
        close = sorted_rows[-1]['close']
        prev_close = sorted_rows[-2]['close'] if len(sorted_rows) >= 2 else close
        ts = sorted_rows[-1]['date']
        price_rows.append({'symbol': name, 'close': close, 'prev_close': prev_close, 'ts': ts})
    if price_rows:
        sb.table('prices').upsert(price_rows, on_conflict='symbol').execute()
        logger.info("Prices: %d index entries stored", len(price_rows))

    # Upload per-index CSVs to R2 — use full history from Supabase
    try:
        from app.r2_storage import get_r2_client, BUCKET, ACCESS_KEY
        if not ACCESS_KEY:
            return
        import tempfile
        client = get_r2_client()
        for name in TRACKED_INDICES:
            r = sb.table('indices').select('date, open, high, low, close').eq('name', name).order('date').execute()
            if not r.data:
                continue
            idf = pd.DataFrame(r.data).sort_values('date')
            key = _index_to_r2_key(name)
            with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as tmp:
                idf.to_csv(tmp.name, index=False)
                client.upload_file(tmp.name, BUCKET, key,
                                   ExtraArgs={'ContentType': 'text/csv', 'CacheControl': 'public, max-age=86400'})
            os.unlink(tmp.name)
        logger.info("R2: %d index CSVs uploaded (full history)", len(TRACKED_INDICES))
    except Exception:
        logger.exception("R2 index upload failed")


if __name__ == '__main__':
    refresh_indices()
