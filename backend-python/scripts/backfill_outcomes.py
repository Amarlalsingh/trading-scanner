#!/usr/bin/env python3
"""Backfill signal outcomes from historical data.

One-time script: for all OPEN signals in signal_history, check historical
price data to determine if target/SL was hit. This gives instant track record
instead of waiting weeks for new signals to play out.

Usage:
  python scripts/backfill_outcomes.py           # all OPEN signals
  python scripts/backfill_outcomes.py --months 6  # only last 6 months
"""
import os
import sys
import logging
import argparse
import pandas as pd
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

from app.supabase_client import get_supabase_client
from app.ingest import EOD2_DAILY_DIR, _read_eod2_csv, _adjust_splits

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("backfill")

MAX_HOLD_DAYS = 30


def backfill(months: int = 6):
    sb = get_supabase_client()
    since = (date.today() - timedelta(days=months * 30)).isoformat()

    # Fetch all OPEN signals
    all_open = []
    offset = 0
    while True:
        r = (sb.table('signal_history').select('*')
             .eq('outcome', 'OPEN')
             .gte('detected_on', since)
             .range(offset, offset + 999).execute())
        batch = r.data or []
        all_open.extend(batch)
        if len(batch) < 1000:
            break
        offset += 1000

    logger.info("Found %d OPEN signals since %s", len(all_open), since)
    if not all_open:
        return

    # Group by symbol
    from collections import defaultdict
    by_symbol = defaultdict(list)
    for s in all_open:
        by_symbol[s['symbol']].append(s)

    daily_dir = os.path.abspath(EOD2_DAILY_DIR)
    updates = []
    today = date.today()

    for symbol, signals in by_symbol.items():
        # Read price data
        csv_path = None
        for name in [f"{symbol.lower()}.csv", f"{symbol}.csv"]:
            p = os.path.join(daily_dir, name)
            if os.path.isfile(p):
                csv_path = p
                break
        if not csv_path:
            continue

        try:
            df = _read_eod2_csv(csv_path)
            df = _adjust_splits(df.copy(), symbol)
            df = df.sort_values('date')
            df['date'] = pd.to_datetime(df['date'])
        except Exception:
            continue

        for sig in signals:
            detected = pd.to_datetime(sig['detected_on']).date() if sig.get('detected_on') else None
            if not detected:
                continue

            entry = sig.get('buy_price')
            target = sig.get('target_price')
            sl = sig.get('stop_loss')
            is_buy = sig.get('signal_type') == 'BUY'

            if not entry or entry <= 0:
                continue

            after = df[df['date'].dt.date > detected]
            if after.empty:
                continue

            days_held = (today - detected).days
            outcome = None
            outcome_date = None
            actual_return = None

            for _, row in after.iterrows():
                row_date = row['date'].date()
                # Stop checking after MAX_HOLD_DAYS from detection
                if (row_date - detected).days > MAX_HOLD_DAYS:
                    break

                if is_buy:
                    if target and row['high'] >= target:
                        outcome = 'TARGET_HIT'
                        actual_return = round((target - entry) / entry * 100, 1)
                        outcome_date = row_date.isoformat()
                        break
                    if sl and row['low'] <= sl:
                        outcome = 'STOPPED_OUT'
                        actual_return = round((sl - entry) / entry * 100, 1)
                        outcome_date = row_date.isoformat()
                        break
                else:
                    if target and row['low'] <= target:
                        outcome = 'TARGET_HIT'
                        actual_return = round((entry - target) / entry * 100, 1)
                        outcome_date = row_date.isoformat()
                        break
                    if sl and row['high'] >= sl:
                        outcome = 'STOPPED_OUT'
                        actual_return = round((entry - sl) / entry * -100, 1)
                        outcome_date = row_date.isoformat()
                        break

            # Expired if > MAX_HOLD_DAYS and no hit
            if not outcome and days_held > MAX_HOLD_DAYS:
                outcome = 'EXPIRED'
                cutoff = detected + timedelta(days=MAX_HOLD_DAYS)
                at_expiry = after[after['date'].dt.date <= cutoff]
                if not at_expiry.empty:
                    exit_price = float(at_expiry['close'].iloc[-1])
                    if is_buy:
                        actual_return = round((exit_price - entry) / entry * 100, 1)
                    else:
                        actual_return = round((entry - exit_price) / entry * 100, 1)
                    outcome_date = at_expiry['date'].iloc[-1].date().isoformat()

            if outcome:
                updates.append({
                    'id': sig['id'],
                    'outcome': outcome,
                    'actual_return_pct': actual_return,
                    'outcome_date': outcome_date,
                })

    # Batch update
    logger.info("Updating %d outcomes", len(updates))
    for u in updates:
        sb.table('signal_history').update({
            'outcome': u['outcome'],
            'actual_return_pct': u['actual_return_pct'],
            'outcome_date': u['outcome_date'],
        }).eq('id', u['id']).execute()

    # Summary
    hits = sum(1 for u in updates if u['outcome'] == 'TARGET_HIT')
    stops = sum(1 for u in updates if u['outcome'] == 'STOPPED_OUT')
    expired = sum(1 for u in updates if u['outcome'] == 'EXPIRED')
    logger.info("Done: %d TARGET_HIT, %d STOPPED_OUT, %d EXPIRED", hits, stops, expired)

    # Re-export track record
    from scripts.refresh_signal_outcomes import _export_track_record
    _export_track_record(sb)
    logger.info("Track record re-exported")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--months", type=int, default=6)
    args = parser.parse_args()
    backfill(args.months)
