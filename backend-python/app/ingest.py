"""Ingest EOD2 CSV data → split-adjust → upload to R2.

Single source of truth: R2 holds the adjusted CSVs. Scanner and all
downstream consumers read from R2 (or the adjusted df returned here).
"""
import logging
import math
import os
import tempfile
from datetime import date, timedelta
from typing import List, Optional, Tuple

import pandas as pd

from . import corp_actions
from .supabase_client import get_supabase_client

logger = logging.getLogger("ingest")

DEFAULT_EOD2_DIR = os.path.join(
    os.path.dirname(__file__), "..", "..", "eod2", "src", "eod2_data", "daily"
)
EOD2_DAILY_DIR = os.getenv("EOD2_DAILY_DIR", DEFAULT_EOD2_DIR)

COMMON_SPLIT_RATIOS = [1.5, 5/3, 2, 3, 4, 5, 10, 20, 50]
MAX_SPLIT_RATIO = 60  # no stock opens 98% lower without a corporate action
MIN_SPLIT_JUMP = 1.3  # previous close / open that makes a day worth checking
OFFICIAL_LOOKBACK_DAYS = 400  # look up NSE's list only for days this recent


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
    """Adjust earlier prices for splits and bonuses the source missed. Returns adjusted df.

    A split shows in the opening price, so the size is judged from the previous close to the open: the close also
    carries that day's real move (BOSCHLTD rose 19.6% on its ex-date and a missing 4x was read as 3x).
    NSE's own list for the day decides when it can be read; otherwise the nearest common ratio does.
    """
    prev = df['close'].shift(1)
    opened = df['open'].where(df['open'] > 0, df['close'])
    days = df.index[((prev / opened) >= MIN_SPLIT_JUMP) | (df['close'] / prev < 0.70)]
    recent = pd.to_datetime(df['date'].iloc[-1]).date() - timedelta(days=OFFICIAL_LOOKBACK_DAYS) if len(df) else None
    for idx in days:
        if idx == 0:
            continue
        raw_ratio = df['close'].iloc[idx - 1] / (df['open'].iloc[idx] if df['open'].iloc[idx] > 0 else df['close'].iloc[idx])
        day = pd.to_datetime(df['date'].iloc[idx]).date()
        known = (corp_actions.on_date(day) or {}).get(symbol.upper()) if day >= recent else None
        if known:
            ratio = corp_actions.missing_factor(raw_ratio, known)
            if ratio == 1.0:
                continue
        else:
            # Not listed as a split or bonus: only a drop that is still there at the close can be one (e.g. a demerger)
            if df['close'].iloc[idx] / df['close'].iloc[idx - 1] >= 0.70:
                continue
            if raw_ratio < 1.4 or raw_ratio > MAX_SPLIT_RATIO:
                continue
            ratio = min(COMMON_SPLIT_RATIOS, key=lambda r: abs(math.log(r / raw_ratio)))
            if abs(ratio - raw_ratio) / ratio > 0.15:
                ratio = round(raw_ratio, 1)
        logger.info("%s: split ratio=%.1fx on %s (%s) — adjusting pre-split data", symbol, ratio, day,
                    "NSE" if known else "guessed from the open")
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


def ingest_symbol(symbol: str, csv_path: str, full: bool = False, known_r2_date: str = None) -> Tuple[int, Optional[pd.DataFrame]]:
    """Ingest a single symbol. Returns (rows_added, adjusted_df).
    
    Fast path: read local EOD2 CSV, adjust splits, upload to R2.
    No R2 download needed — local EOD2 is the source of truth.
    Split adjustment is cached: only re-adjusts if data changed.
    """
    df = _read_eod2_csv(csv_path)
    if df.empty:
        return 0, None
    df = df.sort_values("date").reset_index(drop=True)
    eod2_last = str(df['date'].iloc[-1])

    # Skip entirely if data hasn't changed since last run
    if known_r2_date and eod2_last <= known_r2_date:
        # No new data — adjust locally (fast, no R2 I/O)
        adjusted = _adjust_splits(df.copy(), symbol)
        return 0, adjusted.sort_values("date").reset_index(drop=True)

    # New data exists — adjust and upload to R2
    adjusted = _adjust_splits(df.copy(), symbol)
    adjusted = adjusted.sort_values("date").reset_index(drop=True)
    _upload_r2(symbol, adjusted)
    new_count = len(df[df["date"] > pd.to_datetime(known_r2_date).date()]) if known_r2_date else len(adjusted)
    return new_count, adjusted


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

    from concurrent.futures import ThreadPoolExecutor, as_completed
    def process_one(symbol, path):
        return symbol, ingest_symbol(symbol, path, full=full, known_r2_date=known_dates.get(symbol))

    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = {pool.submit(process_one, sym, path): sym for sym, path in files}
        for future in as_completed(futures):
            sym = futures[future]
            try:
                _, (rows, adj_df) = future.result()
                if rows:
                    upserted += rows
                elif known_dates.get(sym):
                    skipped += 1
                if adj_df is not None:
                    adjusted_data[sym] = adj_df
                ok += 1
            except Exception:
                logger.exception("Failed: %s", sym)
                failed += 1

    logger.info("Done: %d ok, %d failed, %d skipped (unchanged), %d rows upserted", ok, failed, skipped, upserted)
    return adjusted_data
