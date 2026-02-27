#!/usr/bin/env python3
"""Backtest: re-run scanner on historical dates with current logic.

For each trading day in the date range:
- Load candle data as-of that date (truncate future data)
- Run the scanner with today's pattern detection logic
- Collect signals, deduplicate (first detection only per symbol+pattern)
- Evaluate outcomes (target hit / SL hit / expired)
- Export results to signal_history + track_record.json

Deduplication: if the same symbol+pattern is detected on consecutive days,
only the FIRST detection is kept. A signal is considered "same" if it's the
same symbol + same pattern name within 10 trading days.

Usage:
  python scripts/backtest.py --start 2025-12-01 --end 2026-02-26
  python scripts/backtest.py --months 3
"""
import os
import sys
import logging
import argparse
import pandas as pd
from datetime import date, timedelta
from collections import defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("backtest")

from app.ingest import EOD2_DAILY_DIR, _read_eod2_csv, _adjust_splits
from app.scanner import scan_symbol_pure

MAX_HOLD_DAYS = 30
DEDUP_WINDOW_DAYS = 10  # same symbol+pattern within 10 days = duplicate

# Pattern-specific hold periods (days)
HOLD_DAYS = {
    'Bull Flag': 15,
    'Bear Flag': 15,
    'Cup & Handle': 60,
    'Descending Trendline': 30,
    'Ascending Trendline': 30,
    '52W Breakout': 45,
    'Head & Shoulders': 45,
    'Inverse Head & Shoulders': 45,
    'Double Top': 30,
    'Double Bottom': 30,
}

def _get_hold_days(pattern: str) -> int:
    base = pattern.replace(' (W)', '')
    if base.startswith('Surfer'): return 20
    return HOLD_DAYS.get(base, MAX_HOLD_DAYS)


def _get_trading_days(start: date, end: date) -> list[date]:
    """Get list of trading days (weekdays) in range."""
    days = []
    d = start
    while d <= end:
        if d.weekday() < 5:  # Mon-Fri
            days.append(d)
        d += timedelta(days=1)
    return days


def _load_all_csvs() -> dict[str, pd.DataFrame]:
    """Load all EOD2 CSVs into memory."""
    daily_dir = os.path.abspath(EOD2_DAILY_DIR)
    data = {}
    for fname in os.listdir(daily_dir):
        if not fname.endswith('.csv'):
            continue
        symbol = fname.replace('.csv', '').upper()
        try:
            df = _read_eod2_csv(os.path.join(daily_dir, fname))
            df = _adjust_splits(df.copy(), symbol)
            df['date'] = pd.to_datetime(df['date'])
            df = df.sort_values('date').reset_index(drop=True)
            for col in ('open', 'high', 'low', 'close', 'volume'):
                df[col] = pd.to_numeric(df[col], errors='coerce')
            df = df.dropna(subset=['close'])
            if len(df) >= 50:
                df['_date_cache'] = df['date'].dt.date
                data[symbol] = df
        except Exception:
            continue
    logger.info("Loaded %d stock CSVs", len(data))
    return data


def _truncate_to_date(df: pd.DataFrame, as_of: date) -> pd.DataFrame:
    """Return candle data up to and including as_of date. No copy — uses view."""
    # Pre-computed date array avoids repeated .dt.date conversion
    mask = df['_date_cache'] <= as_of
    return df.loc[mask]


def _evaluate_outcome(sig: dict, full_df: pd.DataFrame) -> dict:
    """Check if signal hit target/SL/expired using searchsorted + numpy arrays."""
    detected = pd.to_datetime(sig['detected_on']).date()
    entry = sig.get('buy_price')
    target = sig.get('target_price')
    sl = sig.get('stop_loss')
    is_buy = sig.get('signal_type') == 'BUY'
    hold_days = _get_hold_days(sig.get('pattern', ''))

    if not entry or entry <= 0:
        return {'outcome': 'OPEN', 'actual_return_pct': None, 'outcome_date': None}

    cache = full_df['_date_cache']
    start_idx = cache.searchsorted(detected, side='right')
    cutoff_date = detected + timedelta(days=hold_days)
    end_idx = cache.searchsorted(cutoff_date, side='right')

    if start_idx >= len(full_df):
        return {'outcome': 'OPEN', 'actual_return_pct': None, 'outcome_date': None}

    highs = full_df['high'].values[start_idx:end_idx]
    lows = full_df['low'].values[start_idx:end_idx]
    dates = cache.values[start_idx:end_idx]

    for i in range(len(highs)):
        if is_buy:
            if target and highs[i] >= target:
                return {'outcome': 'TARGET_HIT', 'actual_return_pct': round((target - entry) / entry * 100, 1), 'outcome_date': str(dates[i])}
            if sl and lows[i] <= sl:
                return {'outcome': 'STOPPED_OUT', 'actual_return_pct': round((sl - entry) / entry * 100, 1), 'outcome_date': str(dates[i])}
        else:
            if target and lows[i] <= target:
                return {'outcome': 'TARGET_HIT', 'actual_return_pct': round((entry - target) / entry * 100, 1), 'outcome_date': str(dates[i])}
            if sl and highs[i] >= sl:
                return {'outcome': 'STOPPED_OUT', 'actual_return_pct': round((entry - sl) / entry * -100, 1), 'outcome_date': str(dates[i])}

    # Expired
    if (date.today() - detected).days > hold_days and len(highs) > 0:
        exit_price = float(full_df['close'].values[start_idx + len(highs) - 1])
        ret = round(((exit_price - entry) / entry * 100 if is_buy else (entry - exit_price) / entry * 100), 1)
        return {'outcome': 'EXPIRED', 'actual_return_pct': ret, 'outcome_date': str(dates[-1])}

    return {'outcome': 'OPEN', 'actual_return_pct': None, 'outcome_date': None}


def run_backtest(start: date, end: date):
    all_data = _load_all_csvs()
    trading_days = _get_trading_days(start, end)
    logger.info("Backtesting %d trading days: %s to %s", len(trading_days), start, end)

    # Pre-build per-day price lookup: {symbol: {date_idx: (high, low, close)}}
    # This avoids repeated DataFrame access during outcome checks
    day_prices: dict[str, dict[date, tuple]] = {}
    for sym, df in all_data.items():
        dp = {}
        for i in range(len(df)):
            dp[df['_date_cache'].iloc[i]] = (float(df['high'].values[i]), float(df['low'].values[i]), float(df['close'].values[i]))
        day_prices[sym] = dp

    # Dedup tracker: (symbol, pattern_base) -> last detected date
    last_detected: dict[tuple[str, str], date] = {}
    # Open signals being tracked: list of dicts with detection info
    open_signals: list[dict] = []
    # Completed signals
    all_signals: list[dict] = []

    from concurrent.futures import ProcessPoolExecutor, as_completed
    import multiprocessing
    pool = ProcessPoolExecutor(max_workers=min(multiprocessing.cpu_count(), 4))

    for day_idx, day in enumerate(trading_days):
        # ── Step 1: Check all open signals against today's price ──
        still_open = []
        for sig in open_signals:
            sym = sig['symbol']
            prices = day_prices.get(sym, {}).get(day)
            if not prices:
                still_open.append(sig)
                continue

            hi, lo, cl = prices
            entry = sig['buy_price']
            target = sig.get('target_price')
            sl = sig.get('stop_loss')
            is_buy = sig['signal_type'] == 'BUY'
            hold_days = _get_hold_days(sig.get('pattern', ''))
            days_held = (day - date.fromisoformat(sig['detected_on'])).days

            outcome = None
            if is_buy:
                if target and hi >= target:
                    outcome = {'outcome': 'TARGET_HIT', 'actual_return_pct': round((target - entry) / entry * 100, 1), 'outcome_date': day.isoformat()}
                elif sl and lo <= sl:
                    outcome = {'outcome': 'STOPPED_OUT', 'actual_return_pct': round((sl - entry) / entry * 100, 1), 'outcome_date': day.isoformat()}
            else:
                if target and lo <= target:
                    outcome = {'outcome': 'TARGET_HIT', 'actual_return_pct': round((entry - target) / entry * 100, 1), 'outcome_date': day.isoformat()}
                elif sl and hi >= sl:
                    outcome = {'outcome': 'STOPPED_OUT', 'actual_return_pct': round((entry - sl) / entry * -100, 1), 'outcome_date': day.isoformat()}

            if not outcome and days_held > hold_days:
                ret = round(((cl - entry) / entry * 100 if is_buy else (entry - cl) / entry * 100), 1)
                outcome = {'outcome': 'EXPIRED', 'actual_return_pct': ret, 'outcome_date': day.isoformat()}

            if outcome:
                all_signals.append({**sig, **outcome})
            else:
                still_open.append(sig)

        open_signals = still_open

        # ── Step 2: Detect new signals for today ──
        items = []
        for symbol, full_df in all_data.items():
            last_idx = full_df['_date_cache'].searchsorted(day, side='right')
            if last_idx >= 50:
                items.append((symbol, full_df.iloc[:last_idx]))

        futures = {pool.submit(scan_symbol_pure, sym, trunc): sym for sym, trunc in items}
        for f in as_completed(futures):
            try:
                result = f.result()
                if not result or not result.get('actionable_signals'):
                    continue
                sym = futures[f]
                for sig in result['actionable_signals']:
                    pat_base = sig['pattern'].replace(' (W)', '')
                    key = (sym, pat_base)
                    prev = last_detected.get(key)
                    if prev and (day - prev).days <= DEDUP_WINDOW_DAYS:
                        continue
                    last_detected[key] = day
                    open_signals.append({
                        **sig,
                        'detected_on': day.isoformat(),
                    })
            except Exception:
                pass

        new_today = sum(1 for s in open_signals if s.get('detected_on') == day.isoformat())
        if new_today > 0:
            logger.info("  %s: %d new signals, %d open, %d resolved", day, new_today, len(open_signals), len(all_signals))

        if (day_idx + 1) % 10 == 0:
            logger.info("Progress: %d/%d days (%d signals)", day_idx + 1, len(trading_days), len(all_signals))

    # Remaining open signals — mark as OPEN
    for sig in open_signals:
        all_signals.append({**sig, 'outcome': 'OPEN', 'actual_return_pct': None, 'outcome_date': None})

    pool.shutdown()
    logger.info("Backtest complete: %d total signals (%d resolved, %d open)",
                len(all_signals), sum(1 for s in all_signals if s.get('outcome') != 'OPEN'), len(open_signals))

    # Store results
    _store_and_export(all_signals)


def _store_and_export(signals: list[dict]):
    """Upsert backtest signals to signal_history and export track record."""
    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()

    # Clear old backtest signals (detected_on in our range) and re-insert
    # We upsert on (symbol, pattern, detected_on) — this replaces old signals with new ones
    rows = []
    for sig in signals:
        rows.append({
            'symbol': sig['symbol'],
            'pattern': sig['pattern'],
            'signal_type': sig['signal_type'],
            'detected_on': sig['detected_on'],
            'confidence': sig.get('confidence'),
            'buy_price': sig.get('buy_price'),
            'stop_loss': sig.get('stop_loss'),
            'target_price': sig.get('target_price'),
            'risk_reward': sig.get('risk_reward'),
            'status': sig.get('drawing', {}).get('status') if isinstance(sig.get('drawing'), dict) else sig.get('status'),
            'outcome': sig['outcome'],
            'actual_return_pct': sig.get('actual_return_pct'),
            'outcome_date': sig.get('outcome_date'),
        })

    if rows:
        for i in range(0, len(rows), 500):
            sb.table('signal_history').upsert(rows[i:i+500], on_conflict='symbol,pattern,detected_on').execute()
        logger.info("Upserted %d signals to signal_history", len(rows))

    # Compute and print summary
    closed = [s for s in signals if s['outcome'] != 'OPEN']
    wins = [s for s in closed if s['outcome'] == 'TARGET_HIT']
    losses = [s for s in closed if s['outcome'] == 'STOPPED_OUT']
    expired = [s for s in closed if s['outcome'] == 'EXPIRED']

    logger.info("=== BACKTEST RESULTS ===")
    logger.info("Total: %d | Closed: %d | Open: %d", len(signals), len(closed), len(signals) - len(closed))
    logger.info("Wins: %d | Losses: %d | Expired: %d", len(wins), len(losses), len(expired))
    if closed:
        wr = round(len(wins) / len(closed) * 100, 1)
        returns = [s['actual_return_pct'] for s in closed if s.get('actual_return_pct') is not None]
        avg_ret = round(sum(returns) / len(returns), 1) if returns else 0
        logger.info("Win Rate: %s%% | Avg Return: %s%%", wr, avg_ret)

    # By pattern
    by_pat = defaultdict(lambda: {'w': 0, 'l': 0, 'e': 0, 'rets': []})
    for s in closed:
        p = s['pattern'].replace(' (W)', '')
        bp = by_pat[p]
        if s['outcome'] == 'TARGET_HIT': bp['w'] += 1
        elif s['outcome'] == 'STOPPED_OUT': bp['l'] += 1
        else: bp['e'] += 1
        if s.get('actual_return_pct') is not None: bp['rets'].append(s['actual_return_pct'])

    logger.info("--- By Pattern ---")
    for p, bp in sorted(by_pat.items(), key=lambda x: x[1]['w'] + x[1]['l'], reverse=True):
        total = bp['w'] + bp['l'] + bp['e']
        wr = round(bp['w'] / max(bp['w'] + bp['l'], 1) * 100)
        avg = round(sum(bp['rets']) / len(bp['rets']), 1) if bp['rets'] else 0
        logger.info("  %-30s %3d signals | %2d%% win | avg %+.1f%%", p, total, wr, avg)

    # Re-export track record
    from scripts.refresh_signal_outcomes import _export_track_record
    _export_track_record(sb)

    # Bust cache
    try:
        from app.r2_storage import upload_cache_version
        upload_cache_version()
    except Exception:
        pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Backtest scanner on historical data")
    parser.add_argument("--start", type=str, help="Start date YYYY-MM-DD")
    parser.add_argument("--end", type=str, help="End date YYYY-MM-DD")
    parser.add_argument("--months", type=int, help="Months back from today (alternative to --start/--end)")
    args = parser.parse_args()

    if args.months:
        end_date = date.today() - timedelta(days=1)
        start_date = end_date - timedelta(days=args.months * 30)
    elif args.start and args.end:
        start_date = date.fromisoformat(args.start)
        end_date = date.fromisoformat(args.end)
    else:
        parser.error("Provide --months or --start/--end")

    run_backtest(start_date, end_date)
