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
    """Get the latest date from a known active symbol's CSV to use as cutoff."""
    try:
        eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
        test = os.path.join(eod2_dir, 'bse.csv')
        if os.path.isfile(test):
            import pandas as pd
            last = pd.read_csv(test, usecols=[0]).iloc[-1, 0]
            return {'_latest': str(pd.to_datetime(last).date())}
    except Exception:
        pass
    return {}


def adjust_splits_in_db(symbol: str) -> int:
    """No-op: daily_candles table removed. EOD2 CSVs handle split adjustments natively."""
    return 0


def ingest_symbol(symbol: str, csv_path: str, full: bool = False, last_dates: dict = None) -> int:
    """Ingest a single symbol's CSV — upload to R2. Returns rows processed."""
    df = _read_eod2_csv(csv_path)
    if df.empty:
        return 0
    df = df.sort_values("date")

    # Get cutoff date (last date already in R2)
    cutoff = None
    if not full and last_dates and '_latest' in last_dates:
        cutoff = pd.to_datetime(last_dates['_latest']).date()

    # Get new rows only
    if cutoff:
        new_rows = df[df["date"] > cutoff]
    else:
        new_rows = df

    if new_rows.empty:
        return 0

    # Detect split: compare last old close vs first new close
    has_split = False
    if cutoff and not new_rows.empty:
        old_rows = df[df["date"] <= cutoff]
        if not old_rows.empty:
            last_close = float(old_rows['close'].iloc[-1])
            first_close = float(new_rows['close'].iloc[0])
            if last_close > 0 and (first_close / last_close) < 0.70:
                has_split = True
                logger.info("%s: split detected (%.2f → %.2f)", symbol, last_close, first_close)

    try:
        from .r2_storage import upload_csv, download_csv, ACCESS_KEY
        if not ACCESS_KEY:
            return len(new_rows)

        if has_split or full:
            # Split or full: adjust entire history and reupload
            adjusted = _adjust_splits(df, symbol)
            adjusted = adjusted.sort_values("date")
            import tempfile
            with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as tmp:
                adjusted.to_csv(tmp.name, index=False)
                upload_csv(symbol, tmp.name)
            os.unlink(tmp.name)
        else:
            # No split: download existing R2 file, append new rows, reupload
            r2_path = download_csv(symbol)
            if r2_path:
                existing = pd.read_csv(r2_path)
                existing.columns = [c.strip().lower() for c in existing.columns]
                # Prepare new rows for append
                append_df = new_rows[["date", "open", "high", "low", "close", "volume"]].copy()
                append_df["date"] = append_df["date"].astype(str)
                combined = pd.concat([existing, append_df], ignore_index=True)
                combined.to_csv(r2_path, index=False)
                upload_csv(symbol, r2_path)
                os.unlink(r2_path)
            else:
                # First time — upload full adjusted CSV
                adjusted = _adjust_splits(df, symbol)
                adjusted = adjusted.sort_values("date")
                import tempfile
                with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as tmp:
                    adjusted.to_csv(tmp.name, index=False)
                    upload_csv(symbol, tmp.name)
                os.unlink(tmp.name)
    except Exception:
        logger.exception("R2 upload failed: %s", symbol)

    return len(new_rows)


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
