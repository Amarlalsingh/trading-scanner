"""EOD2 backfill adapter

Reads EOD2-style CSV files (one per symbol) and upserts candles into Supabase
using `upsert_daily_candles(symbol, candles_list)` from `supabase_client`.

This is intentionally conservative: it normalizes common column names and
performs upserts in batches. Testing should be performed against a staging
Supabase instance or with `--dry-run`.
"""
from __future__ import annotations

import argparse
import logging
import os
from typing import List, Optional

import pandas as pd

from ..supabase_client import upsert_daily_candles

logger = logging.getLogger("eod2_adapter")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _normalize_df(df: pd.DataFrame) -> pd.DataFrame:
    # Map common column names to standardized names
    cols = {c.lower(): c for c in df.columns}

    mapping = {}
    # date
    for candidate in ("date", "day", "dt", "timestamp"):
        if candidate in cols:
            mapping[cols[candidate]] = "date"
            break

    # price columns
    for candidate in ("open", "o", "open_price"):
        if candidate in cols:
            mapping[cols[candidate]] = "open"
            break
    for candidate in ("high", "h", "high_price"):
        if candidate in cols:
            mapping[cols[candidate]] = "high"
            break
    for candidate in ("low", "l", "low_price"):
        if candidate in cols:
            mapping[cols[candidate]] = "low"
            break
    for candidate in ("close", "c", "close_price"):
        if candidate in cols:
            mapping[cols[candidate]] = "close"
            break
    for candidate in ("volume", "v", "vol"):
        if candidate in cols:
            mapping[cols[candidate]] = "volume"
            break

    df = df.rename(columns=mapping)

    # Ensure date column exists and is date-only
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"]).dt.date

    # Ensure numeric columns are numeric
    for col in ("open", "high", "low", "close", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    # Keep only the columns we need
    wanted = [c for c in ("date", "open", "high", "low", "close", "volume") if c in df.columns]
    return df[wanted]


def import_eod2_csv(file_path: str, symbol: Optional[str] = None, dry_run: bool = False, batch_size: int = 500) -> int:
    """Import a single EOD2 CSV file into Supabase.

    Returns number of rows processed.
    """
    logger.info("Importing %s", file_path)
    df = pd.read_csv(file_path)
    if df.empty:
        logger.info("Skipping empty file %s", file_path)
        return 0

    df = _normalize_df(df)

    # Infer symbol from filename if not provided
    if not symbol:
        base = os.path.basename(file_path)
        symbol = os.path.splitext(base)[0]

    # Convert to list of dicts sorted ascending by date
    df = df.sort_values("date")
    records = df.to_dict("records")

    if dry_run:
        logger.info("Dry-run: would upsert %d candles for %s", len(records), symbol)
        return len(records)

    # Upsert in batches to avoid huge payloads
    total = 0
    for i in range(0, len(records), batch_size):
        batch = records[i : i + batch_size]
        upsert_daily_candles(symbol, batch)
        total += len(batch)

    logger.info("Imported %d candles for %s", total, symbol)
    return total


def import_eod2_folder(folder: str, dry_run: bool = False, limit: Optional[int] = None, batch_size: int = 500) -> None:
    files = [os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith('.csv')]
    files.sort()
    if limit:
        files = files[:limit]

    total_rows = 0
    for fp in files:
        try:
            rows = import_eod2_csv(fp, dry_run=dry_run, batch_size=batch_size)
            total_rows += rows
        except Exception:
            logger.exception("Failed importing %s", fp)

    logger.info("Finished importing folder %s, total rows %d", folder, total_rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Import EOD2 CSV folder into Supabase')
    parser.add_argument('--folder', required=True, help='Path to folder containing EOD2 CSV files')
    parser.add_argument('--dry-run', action='store_true', help='Do not call Supabase; just print counts')
    parser.add_argument('--limit', type=int, help='Limit number of files to import')
    parser.add_argument('--batch-size', type=int, default=500, help='Batch size for upserts')
    args = parser.parse_args(argv)

    import_eod2_folder(args.folder, dry_run=args.dry_run, limit=args.limit, batch_size=args.batch_size)


if __name__ == '__main__':
    main()
