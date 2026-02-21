"""Ingest EOD2 CSV data → split-adjust → upload to R2.

Single source of truth: R2 holds the adjusted CSVs. Scanner and all
downstream consumers read from R2 (or the adjusted df returned here).
"""
import logging
import os
import tempfile
from datetime import date
from typing import List, Optional, Tuple

import pandas as pd

from .supabase_client import get_supabase_client

logger = logging.getLogger("ingest")

DEFAULT_EOD2_DIR = os.path.join(
    os.path.dirname(__file__), "..", "..", "eod2", "src", "eod2_data", "daily"
)
EOD2_DAILY_DIR = os.getenv("EOD2_DAILY_DIR", DEFAULT_EOD2_DIR)

COMMON_SPLIT_RATIOS = [1.5, 5/3, 2, 3, 4, 5, 10]
MAX_SPLIT_RATIO = 10  # anything above this is not a real split


def _read_eod2_csv(path: str) -> pd.DataFrame:
    """Read an EOD2 CSV and normalize columns."""
    df = pd.read_csv(path)
    if df.empty:
        return df
    df.columns = [c.strip().lower() for c in df.columns]
    df["date"] = pd.to_datetime(df["date"]).dt.date
    for col in ("open", "high", "low", "close", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df[["date", "open", "high", "low", "close", "volume"]].dropna(
        subset=["date", "close"]
    ).replace([float('inf'), float('-inf')], pd.NA).dropna()


def _adjust_splits(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Detect and adjust stock splits. Returns adjusted df."""
    pct = df['close'].pct_change()
    splits = df.index[pct < -0.30]
    for idx in splits:
        if idx == 0:
            continue
        raw_ratio = df['close'].iloc[idx - 1] / df['close'].iloc[idx]
        if raw_ratio < 1.4 or raw_ratio > MAX_SPLIT_RATIO:
            continue
        ratio = min(COMMON_SPLIT_RATIOS, key=lambda r: abs(r - raw_ratio))
        if abs(ratio - raw_ratio) / ratio > 0.15:
            ratio = round(raw_ratio, 1)
        logger.info("%s: split ratio=%.1fx — adjusting pre-split data", symbol, ratio)
        for col in ['open', 'high', 'low', 'close']:
            df.loc[:idx - 1, col] = (df.loc[:idx - 1, col] / ratio).round(2)
        df.loc[:idx - 1, 'volume'] = (df.loc[:idx - 1, 'volume'] * ratio).astype(int)
    return df


def adjust_splits_in_db(symbol: str) -> int:
    """No-op: kept for backward compat."""
    return 0


def _download_r2(symbol: str):
    """Download existing R2 CSV. Returns (df, tmp_path) or (None, None)."""
    try:
        from .r2_storage import download_csv, ACCESS_KEY
        if not ACCESS_KEY:
            return None, None
        path = download_csv(symbol)
        if not path:
            return None, None
        df = pd.read_csv(path)
        df.columns = [c.strip().lower() for c in df.columns]
        df['date'] = pd.to_datetime(df['date']).dt.date
        return df, path
    except Exception:
        return None, None


def _upload_r2(symbol: str, df: pd.DataFrame):
    """Upload df as CSV to R2."""
    try:
        from .r2_storage import upload_csv, ACCESS_KEY
        if not ACCESS_KEY:
            return
        with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as tmp:
            df.to_csv(tmp.name, index=False)
            upload_csv(symbol, tmp.name)
        os.unlink(tmp.name)
    except Exception:
        logger.exception("R2 upload failed: %s", symbol)


def ingest_symbol(symbol: str, csv_path: str, full: bool = False) -> Tuple[int, Optional[pd.DataFrame]]:
    """Ingest a single symbol. Returns (rows_added, adjusted_df).
    
    adjusted_df is the full split-adjusted dataframe for scanner use.
    """
    df = _read_eod2_csv(csv_path)
    if df.empty:
        return 0, None
    df = df.sort_values("date").reset_index(drop=True)

    # Download existing R2 file to get true cutoff
    r2_df, r2_path = _download_r2(symbol)
    if r2_path:
        try:
            os.unlink(r2_path)
        except Exception:
            pass

    if full or r2_df is None:
        # First time or full backfill: adjust entire history, upload
        adjusted = _adjust_splits(df.copy(), symbol)
        adjusted = adjusted.sort_values("date").reset_index(drop=True)
        _upload_r2(symbol, adjusted)
        return len(adjusted), adjusted

    # Get last date in R2 (true cutoff)
    r2_last_date = r2_df['date'].max()

    # New rows from EOD2 that aren't in R2 yet
    new_rows = df[df["date"] > r2_last_date]
    if new_rows.empty:
        return 0, r2_df  # R2 is already up to date, return it for scanner

    # Detect split: compare R2's last close vs first new close
    r2_last_close = float(r2_df['close'].iloc[-1])
    first_new_close = float(new_rows['close'].iloc[0])
    has_split = r2_last_close > 0 and (first_new_close / r2_last_close) < 0.70

    if has_split:
        # Split: re-adjust full EOD2 history and reupload
        logger.info("%s: split detected (%.2f → %.2f)", symbol, r2_last_close, first_new_close)
        adjusted = _adjust_splits(df.copy(), symbol)
        adjusted = adjusted.sort_values("date").reset_index(drop=True)
        _upload_r2(symbol, adjusted)
        return len(new_rows), adjusted
    else:
        # No split: append new rows to R2 data
        append_df = new_rows[["date", "open", "high", "low", "close", "volume"]].copy()
        combined = pd.concat([r2_df, append_df], ignore_index=True)
        combined = combined.sort_values("date").reset_index(drop=True)
        _upload_r2(symbol, combined)
        return len(new_rows), combined


# ---------------------------------------------------------------------------
# Bulk ingest
# ---------------------------------------------------------------------------

SKIP_PREFIXES = ('NIFTY', 'NIF100', 'NIF50', 'NEXT50', 'NEXT30')
SKIP_SUFFIXES = ('ETF', 'BEES', 'IETF', 'BETF')
SKIP_CONTAINS = ('LIQUID', 'GOLDETF', 'SILVRETF', 'SILVETF')


def _should_skip(sym: str) -> bool:
    return (any(sym.startswith(p) for p in SKIP_PREFIXES) or
            any(sym.endswith(p) for p in SKIP_SUFFIXES) or
            any(p in sym for p in SKIP_CONTAINS) or
            ' ' in sym or '(' in sym)


def ingest_daily_data(symbols: Optional[List[str]] = None, full: bool = False,
                      limit: Optional[int] = None) -> dict:
    """Ingest EOD2 CSVs → R2. Returns {symbol: adjusted_df} for scanner use."""
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
    if not os.path.isdir(eod2_dir):
        logger.error("EOD2 daily dir not found: %s", eod2_dir)
        return {}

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
                if _should_skip(sym):
                    continue
                files.append((sym, os.path.join(eod2_dir, f)))

    if limit:
        files = files[:limit]

    logger.info("Ingesting %d symbols from %s (full=%s)", len(files), eod2_dir, full)

    # Get last known dates from prices table to skip unchanged symbols
    sb = get_supabase_client()
    known_dates = {}
    try:
        r = sb.table('prices').select('symbol,ts').execute()
        known_dates = {row['symbol']: row['ts'] for row in (r.data or []) if row.get('ts')}
    except Exception:
        pass

    adjusted_data = {}
    ok, failed, upserted, skipped = 0, 0, 0, 0
    for symbol, path in files:
        try:
            # Quick check: if EOD2 file's last date matches prices table, skip R2 entirely
            if not full and symbol in known_dates:
                try:
                    last_line = pd.read_csv(path, usecols=[0]).iloc[-1, 0]
                    eod2_last = str(pd.to_datetime(last_line).date())
                    if eod2_last <= known_dates[symbol]:
                        # Data hasn't changed — just read and adjust locally, skip R2
                        df = _read_eod2_csv(path)
                        if not df.empty:
                            adjusted_data[symbol] = _adjust_splits(df.sort_values('date').reset_index(drop=True), symbol)
                        skipped += 1
                        ok += 1
                        continue
                except Exception:
                    pass  # Fall through to normal ingest

            rows, adj_df = ingest_symbol(symbol, path, full=full)
            if rows:
                upserted += rows
            if adj_df is not None:
                adjusted_data[symbol] = adj_df
            ok += 1
        except Exception:
            logger.exception("Failed: %s", symbol)
            failed += 1

    logger.info("Done: %d ok, %d failed, %d skipped (unchanged), %d rows upserted", ok, failed, skipped, upserted)
    return adjusted_data
