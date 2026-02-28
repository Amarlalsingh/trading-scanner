#!/usr/bin/env python3
"""Independent label generation for ML training.

Labels every stock-day by actual price outcome — completely independent
of our rule-based scanner. The ML model learns what chart patterns
precede profitable moves without any human-defined rules.

Label definition:
  1 (win)  — price went up >WIN_PCT% before dropping >LOSS_PCT% in next HORIZON days
  0 (loss) — price dropped >LOSS_PCT% before going up >WIN_PCT%, or neither happened

This is the correct approach: the model discovers patterns from data,
not from our rules.

Output: data/ml_signals.json (same format as optimizer output, compatible
        with extract_features.py)

Usage:
  python scripts/label_data.py --months 60
  python scripts/label_data.py --months 60 --win-pct 8 --loss-pct 3 --horizon 30
"""
import os
import sys
import json
import logging
import argparse
import numpy as np
import pandas as pd
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("label_data")

from app.ingest import EOD2_DAILY_DIR, _read_eod2_csv, _adjust_splits

# Label parameters — tune these based on your trading style
WIN_PCT   = 8.0   # % gain to count as win
LOSS_PCT  = 3.0   # % loss to count as loss (stop out)
HORIZON   = 30    # trading days to evaluate outcome
MIN_WINDOW = 60   # minimum history needed before a sample


def _get_trading_days(start: date, end: date) -> list[date]:
    days, d = [], start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def _load_csvs(start: date) -> dict[str, pd.DataFrame]:
    daily_dir = os.path.abspath(EOD2_DAILY_DIR)
    data = {}
    # Need data from MIN_WINDOW days before start
    load_from = start - timedelta(days=MIN_WINDOW * 2)
    for fname in os.listdir(daily_dir):
        if not fname.endswith('.csv'):
            continue
        symbol = fname.replace('.csv', '').upper()
        # Skip ETFs and indices
        skip_suffixes = ('ETF', 'BEES', 'IETF', 'BETF')
        skip_contains = ('LIQUID', 'GOLDETF', 'NIFTY', 'SENSEX')
        s = symbol.upper()
        if any(s.endswith(x) for x in skip_suffixes) or any(x in s for x in skip_contains):
            continue
        try:
            df = _read_eod2_csv(os.path.join(daily_dir, fname))
            df = _adjust_splits(df.copy(), symbol)
            df['date'] = pd.to_datetime(df['date'])
            df = df.sort_values('date').reset_index(drop=True)
            for col in ('open', 'high', 'low', 'close', 'volume'):
                df[col] = pd.to_numeric(df[col], errors='coerce')
            df = df.dropna(subset=['close'])
            # Only keep stocks with enough history
            if len(df) >= MIN_WINDOW + HORIZON + 10:
                df['_d'] = df['date'].dt.date
                data[symbol] = df
        except Exception:
            continue
    logger.info("Loaded %d stock CSVs", len(data))
    return data


def _label_outcome(closes: np.ndarray, highs: np.ndarray, lows: np.ndarray,
                   entry_idx: int, win_pct: float, loss_pct: float, horizon: int) -> int | None:
    """Label a single entry point.
    
    Returns:
        1  — price hit +win_pct% before -loss_pct% (win)
        0  — price hit -loss_pct% before +win_pct% (loss)
        None — neither happened within horizon (skip — ambiguous)
    """
    if entry_idx + 1 >= len(closes):
        return None

    entry = closes[entry_idx]
    if entry <= 0:
        return None

    win_target  = entry * (1 + win_pct / 100)
    loss_target = entry * (1 - loss_pct / 100)

    end = min(entry_idx + 1 + horizon, len(closes))
    for i in range(entry_idx + 1, end):
        if highs[i] >= win_target:
            return 1   # hit win target first
        if lows[i] <= loss_target:
            return 0   # hit loss target first

    return None  # neither — skip this sample


def label_all(start: date, end: date,
              win_pct: float = WIN_PCT,
              loss_pct: float = LOSS_PCT,
              horizon: int = HORIZON) -> list[dict]:
    """Label every stock-day in the date range."""
    all_data = _load_csvs(start)
    trading_days = _get_trading_days(start, end)
    trading_day_set = set(trading_days)

    records = []
    total_stocks = len(all_data)

    for stock_idx, (sym, df) in enumerate(all_data.items()):
        if stock_idx % 300 == 0:
            logger.info("Labeling: %d/%d stocks | %d samples so far", stock_idx, total_stocks, len(records))

        dates  = df['_d'].values
        closes = df['close'].values.astype(float)
        highs  = df['high'].values.astype(float)
        lows   = df['low'].values.astype(float)

        for i, d in enumerate(dates):
            # Only label trading days in our range
            if d < start or d > end:
                continue
            if d not in trading_day_set:
                continue
            # Need MIN_WINDOW days of history before this point
            if i < MIN_WINDOW:
                continue
            # Need HORIZON days of future data
            if i + HORIZON >= len(dates):
                continue

            label = _label_outcome(closes, highs, lows, i, win_pct, loss_pct, horizon)
            if label is None:
                continue  # ambiguous — skip

            records.append({
                'symbol':      sym,
                'pattern':     'raw',          # no pattern — raw price data
                'signal_type': 'BUY',
                'detected_on': d.isoformat(),
                'entry':       float(closes[i]),
                'outcome':     'TARGET_HIT' if label == 1 else 'STOPPED_OUT',
                'return_pct':  win_pct if label == 1 else -loss_pct,
                'days_held':   horizon,
                'label':       label,
            })

    wins = sum(r['label'] for r in records)
    logger.info("Labeled %d samples | win rate: %.1f%%",
                len(records), wins / len(records) * 100 if records else 0)
    return records


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--months",   type=int,   default=60)
    parser.add_argument("--win-pct",  type=float, default=WIN_PCT)
    parser.add_argument("--loss-pct", type=float, default=LOSS_PCT)
    parser.add_argument("--horizon",  type=int,   default=HORIZON)
    args = parser.parse_args()

    end_date   = date.today() - timedelta(days=HORIZON + 5)  # leave room for labeling
    start_date = end_date - timedelta(days=args.months * 30)

    logger.info("Labeling %d months: %s → %s", args.months, start_date, end_date)
    logger.info("Win: +%.0f%% | Loss: -%.0f%% | Horizon: %d days", args.win_pct, args.loss_pct, args.horizon)

    records = label_all(start_date, end_date, args.win_pct, args.loss_pct, args.horizon)

    # Shuffle by date to avoid alphabetical stock bias in train/test split
    import random
    random.shuffle(records)
    logger.info("Shuffled %d records", len(records))

    out_path = os.path.join(ROOT, 'data', 'ml_signals.json')
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w') as f:
        json.dump(records, f)

    wins = sum(r['label'] for r in records)
    logger.info("Saved %d labeled samples → %s", len(records), out_path)
    print(f"\n✅ {len(records):,} labeled samples | {wins/len(records)*100:.1f}% win rate")
    print(f"   Saved to {out_path}")
    print(f"\nNext: python scripts/extract_features.py")


if __name__ == "__main__":
    main()
