"""Ingest EOD2 CSV data into Supabase.

Reads CSV files from the EOD2 `src/eod2_data/daily` folder and upserts
OHLCV candles into the `daily_candles` table. Supports full backfill
and incremental updates (only inserts rows newer than the last stored date).
"""
import logging
import os
from datetime import date
from typing import List, Optional

import pandas as pd

from .supabase_client import get_supabase_client, upsert_daily_candles, get_last_candle_date

logger = logging.getLogger("ingest")

# Default path to EOD2 daily CSV folder — override via EOD2_DAILY_DIR env var
DEFAULT_EOD2_DIR = os.path.join(
    os.path.dirname(__file__), "..", "..", "eod2", "src", "eod2_data", "daily"
)
EOD2_DAILY_DIR = os.getenv("EOD2_DAILY_DIR", DEFAULT_EOD2_DIR)


def _read_eod2_csv(path: str) -> pd.DataFrame:
    """Read an EOD2 CSV and normalize columns to (date, open, high, low, close, volume)."""
    df = pd.read_csv(path)
    if df.empty:
        return df

    # EOD2 format: Date,Open,High,Low,Close,Volume,Series,TOTAL_TRADES,QTY_PER_TRADE,DLV_QTY
    df.columns = [c.strip().lower() for c in df.columns]

    df["date"] = pd.to_datetime(df["date"]).dt.date
    for col in ("open", "high", "low", "close", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df[["date", "open", "high", "low", "close", "volume"]].dropna(subset=["date", "close"]).replace([float('inf'), float('-inf')], pd.NA).dropna()


COMMON_SPLIT_RATIOS = [1.5, 5/3, 2, 3, 4, 5, 10]


def _adjust_splits(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Detect and adjust stock splits in-place. Returns adjusted df."""
    pct = df['close'].pct_change()
    splits = df.index[pct < -0.30]
    for idx in splits:
        if idx == 0:
            continue
        raw_ratio = df['close'].iloc[idx - 1] / df['close'].iloc[idx]
        if raw_ratio < 1.4:
            continue
        ratio = min(COMMON_SPLIT_RATIOS, key=lambda r: abs(r - raw_ratio))
        if abs(ratio - raw_ratio) / ratio > 0.15:
            ratio = round(raw_ratio, 1)
        logger.info("%s: split detected, ratio=%.1fx — adjusting pre-split data", symbol, ratio)
        for col in ['open', 'high', 'low', 'close']:
            df.loc[:idx - 1, col] = (df.loc[:idx - 1, col] / ratio).round(2)
        df.loc[:idx - 1, 'volume'] = (df.loc[:idx - 1, 'volume'] * ratio).astype(int)
    return df


def _get_all_last_dates() -> dict:
    """Fetch last candle date quickly using a known symbol."""
    from .supabase_client import get_supabase_client
    sb = get_supabase_client()
    # Use a known active symbol to get the latest date fast
    r = sb.table('daily_candles').select('ts').eq('symbol', 'BSE').order('ts', desc=True).limit(1).execute()
    if not r.data:
        return {}
    return {'_latest': r.data[0]['ts']}


def adjust_splits_in_db(symbol: str) -> int:
    """Fetch full price history from DB, detect splits, adjust all pre-split rows. Returns splits fixed."""
    sb = get_supabase_client()

    # Fetch all candles for this symbol (paginated)
    all_rows = []
    page_size = 1000
    offset = 0
    while True:
        r = sb.table('daily_candles').select('ts, open, high, low, close, volume') \
            .eq('symbol', symbol).order('ts').range(offset, offset + page_size - 1).execute()
        if not r.data:
            break
        all_rows.extend(r.data)
        if len(r.data) < page_size:
            break
        offset += page_size

    if len(all_rows) < 5:
        return 0

    df = pd.DataFrame(all_rows)
    df['ts'] = pd.to_datetime(df['ts'])
    df = df.sort_values('ts').reset_index(drop=True)

    pct = df['close'].pct_change()
    split_indices = df.index[(pct < -0.30)].tolist()
    if not split_indices:
        return 0

    splits_fixed = 0
    for idx in split_indices:
        if idx == 0:
            continue
        raw_ratio = df['close'].iloc[idx - 1] / df['close'].iloc[idx]
        if raw_ratio < 1.4:
            continue
        ratio = min(COMMON_SPLIT_RATIOS, key=lambda r: abs(r - raw_ratio))
        if abs(ratio - raw_ratio) / ratio > 0.15:
            ratio = round(raw_ratio, 1)

        split_ts = str(df['ts'].iloc[idx].date())
        logger.info("%s: split on %s ratio=%.1fx — adjusting %d pre-split rows in DB", symbol, split_ts, ratio, idx)

        # Adjust in-memory so subsequent splits in same stock are chained correctly
        for col in ['open', 'high', 'low', 'close']:
            df.loc[:idx - 1, col] = (df.loc[:idx - 1, col] / ratio).round(2)
        df.loc[:idx - 1, 'volume'] = (df.loc[:idx - 1, 'volume'] * ratio).astype(int)

        # Write adjusted rows back to DB in batches
        pre_split = df.iloc[:idx]
        rows_to_upsert = [{
            'symbol': symbol, 'ts': str(r['ts'].date()),
            'open': float(r['open']), 'high': float(r['high']),
            'low': float(r['low']), 'close': float(r['close']),
            'volume': int(r['volume']),
        } for _, r in pre_split.iterrows()]

        for i in range(0, len(rows_to_upsert), 500):
            sb.table('daily_candles').upsert(rows_to_upsert[i:i + 500]).execute()

        splits_fixed += 1

    return splits_fixed



    """Ingest a single symbol's CSV into Supabase. Returns rows upserted."""
    df = _read_eod2_csv(csv_path)
    if df.empty:
        return 0

    # Detect splits before adjusting
    has_split = (df['close'].pct_change() < -0.30).any()
    df = _adjust_splits(df, symbol)

    # If split detected, upsert ALL rows (adjusted) to fix historical data in DB
    if not full and not has_split:
        # Use cached last date if available, otherwise fetch per-symbol
        if last_dates and '_latest' in last_dates:
            cutoff = pd.to_datetime(last_dates['_latest']).date()
        else:
            last = get_last_candle_date(symbol)
            cutoff = pd.to_datetime(last).date() if last else None
        if cutoff:
            df = df[df["date"] > cutoff]

    if df.empty:
        return 0

    df = df.sort_values("date")
    records = df.to_dict("records")

    # Batch upsert (500 rows at a time)
    for i in range(0, len(records), 500):
        upsert_daily_candles(symbol, records[i : i + 500])

    # After ingesting, check full DB history for splits (catches splits older than CSV window)
    if has_split:
        adjust_splits_in_db(symbol)

    # Upload updated CSV to R2 (async-safe: runs after DB upsert)
    try:
        from .r2_storage import upload_csv, ACCESS_KEY
        if ACCESS_KEY:
            upload_csv(symbol, csv_path)
    except Exception:
        pass  # R2 upload failure never blocks ingestion

    return len(records)


def ingest_daily_data(symbols: Optional[List[str]] = None, full: bool = False, limit: Optional[int] = None):
    """Ingest EOD2 CSVs into Supabase.

    If `symbols` is None, ingests all CSV files found in EOD2_DAILY_DIR.
    """
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)

    if not os.path.isdir(eod2_dir):
        logger.error("EOD2 daily dir not found: %s", eod2_dir)
        logger.error("Clone eod2 first: git clone --recurse-submodules https://github.com/BennyThadikaran/eod2.git")
        return

    # Skip index/ETF files with special chars or known prefixes
    SKIP_PREFIXES = ('NIFTY', 'NIF100', 'NIF50', 'NEXT50', 'NEXT30')
    SKIP_SUFFIXES = ('ETF', 'BEES', 'IETF', 'BETF')
    SKIP_CONTAINS = ('LIQUID', 'GOLDETF', 'SILVRETF', 'SILVETF')

    if symbols:
        files = []
        for s in symbols:
            path = os.path.join(eod2_dir, f"{s}.csv")
            if not os.path.isfile(path):
                path = os.path.join(eod2_dir, f"{s.lower()}.csv")
            if os.path.isfile(path):
                files.append((s.upper(), path))
    else:
        files = []
        for f in sorted(os.listdir(eod2_dir)):
            if f.lower().endswith(".csv"):
                sym = os.path.splitext(f)[0].upper()
                if any(sym.startswith(p) for p in SKIP_PREFIXES) or any(sym.endswith(p) for p in SKIP_SUFFIXES) or any(p in sym for p in SKIP_CONTAINS) or ' ' in sym or '(' in sym:
                    continue
                files.append((sym, os.path.join(eod2_dir, f)))

    if limit:
        files = files[:limit]

    logger.info("Ingesting %d symbols from %s (full=%s)", len(files), eod2_dir, full)

    # Fetch last date once (not per-symbol)
    last_dates = {} if full else _get_all_last_dates()
    if last_dates:
        logger.info("Last candle date in DB: %s", last_dates.get('_latest', 'none'))

    ok, failed, upserted = 0, 0, 0
    for symbol, path in files:
        try:
            rows = ingest_symbol(symbol, path, full=full, last_dates=last_dates)
            if rows:
                upserted += rows
            ok += 1
        except Exception:
            logger.exception("Failed: %s", symbol)
            failed += 1

    logger.info("Done: %d ok, %d failed, %d total rows upserted", ok, failed, upserted)
