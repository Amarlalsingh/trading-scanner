#!/usr/bin/env python3
"""Backtest: re-run scanner on historical dates with current logic.

For each trading day in the date range:
- Load candle data as-of that date (truncate future data)
- Run the scanner with today's pattern detection logic
- Collect signals, deduplicate (first detection only per symbol+pattern)
- Evaluate outcomes using pattern-appropriate exit strategies:

  Surfer signals  → EMA-trailing exit (Minervini style)
    - Trail SL to EMA value each day
    - Exit when close < EMA (trend broken)
    - Hard initial SL still active (protects against gap-downs)
    - No fixed target — let winners run

  Breakout signals (52W, chart patterns) → Fixed target + SL
    - Exit when high >= target (TARGET_HIT)
    - Exit when low <= SL (STOPPED_OUT)
    - Expire after hold period at close price

Deduplication: same symbol+pattern within 10 trading days = duplicate.

Usage:
  python scripts/backtest.py --start 2025-12-01 --end 2026-02-26
  python scripts/backtest.py --months 3
"""
import os
import sys
import logging
import argparse
import numpy as np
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
DEDUP_WINDOW_DAYS = 10

HOLD_DAYS = {
    'Bull Flag': 15, 'Bear Flag': 15, 'Cup & Handle': 60,
    'Descending Trendline': 30, 'Ascending Trendline': 30,
    '52W Breakout': 45, 'Head & Shoulders': 45,
    'Inverse Head & Shoulders': 45, 'Double Top': 30, 'Double Bottom': 30,
}

def _get_hold_days(pattern: str) -> int:
    base = pattern.replace(' (W)', '')
    if base.startswith('Surfer'): return 40  # longer hold — trailing exit, not fixed
    return HOLD_DAYS.get(base, MAX_HOLD_DAYS)

def _is_surfer(pattern: str) -> bool:
    return pattern.startswith('Surfer')

def _get_trading_days(start: date, end: date) -> list[date]:
    days = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def _load_all_csvs() -> dict[str, pd.DataFrame]:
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


def _precompute_emas(df: pd.DataFrame, periods: list[int]) -> dict[int, dict[date, float]]:
    """Pre-compute EMA values for each period, keyed by date."""
    closes = df['close'].values.astype(float)
    dates = df['_date_cache'].values
    result = {}
    for period in periods:
        if len(closes) < period:
            continue
        k = 2.0 / (period + 1)
        ema = np.empty(len(closes))
        ema[:period] = np.nan
        ema[period - 1] = closes[:period].mean()
        for i in range(period, len(closes)):
            ema[i] = closes[i] * k + ema[i - 1] * (1 - k)
        result[period] = {dates[i]: float(ema[i]) for i in range(period - 1, len(closes))}
    return result


def run_backtest(start: date, end: date):
    all_data = _load_all_csvs()
    trading_days = _get_trading_days(start, end)
    logger.info("Backtesting %d trading days: %s to %s", len(trading_days), start, end)

    # Pre-build OHLC lookup: {symbol: {date: (high, low, close)}}
    day_prices: dict[str, dict[date, tuple]] = {}
    for sym, df in all_data.items():
        dp = {}
        for i in range(len(df)):
            dp[df['_date_cache'].iloc[i]] = (
                float(df['high'].values[i]),
                float(df['low'].values[i]),
                float(df['close'].values[i]),
            )
        day_prices[sym] = dp

    # Pre-compute EMA values for all surfer periods: {symbol: {period: {date: ema_value}}}
    SURFER_PERIODS = [9, 21, 50, 63]
    ema_cache: dict[str, dict[int, dict[date, float]]] = {}
    for sym, df in all_data.items():
        ema_cache[sym] = _precompute_emas(df, SURFER_PERIODS)

    last_detected: dict[tuple[str, str], date] = {}
    open_signals: list[dict] = []
    all_signals: list[dict] = []

    for day_idx, day in enumerate(trading_days):
        # ── Check open signals against today's price ──────────────────────────
        still_open = []
        for sig in open_signals:
            sym = sig['symbol']
            prices = day_prices.get(sym, {}).get(day)
            if not prices:
                still_open.append(sig)
                continue

            hi, lo, cl = prices
            entry = sig['buy_price']
            is_buy = sig['signal_type'] == 'BUY'
            hold_days = _get_hold_days(sig.get('pattern', ''))
            days_held = (day - date.fromisoformat(sig['detected_on'])).days
            outcome = None

            if _is_surfer(sig.get('pattern', '')):
                # ── Surfer: EMA-trailing exit ──────────────────────────────────
                ema_period = sig.get('drawing', {}).get('ema_period') or sig.get('ema_period')
                hard_sl = sig.get('stop_loss')  # initial hard SL — never removed

                # Get today's EMA value
                ema_today = None
                if ema_period and sym in ema_cache:
                    ema_today = ema_cache[sym].get(ema_period, {}).get(day)

                if is_buy:
                    # Hard SL hit (gap-down protection)
                    if hard_sl and lo <= hard_sl:
                        ret = round((hard_sl - entry) / entry * 100, 1)
                        outcome = {'outcome': 'STOPPED_OUT', 'actual_return_pct': ret, 'outcome_date': day.isoformat()}
                    # EMA trailing exit: close below EMA = trend broken
                    elif ema_today and cl < ema_today:
                        ret = round((cl - entry) / entry * 100, 1)
                        # Win if profitable, loss if not
                        o = 'TARGET_HIT' if ret > 0 else 'STOPPED_OUT'
                        outcome = {'outcome': o, 'actual_return_pct': ret, 'outcome_date': day.isoformat()}
                    # Max hold expired
                    elif days_held > hold_days:
                        ret = round((cl - entry) / entry * 100, 1)
                        outcome = {'outcome': 'EXPIRED', 'actual_return_pct': ret, 'outcome_date': day.isoformat()}
                else:
                    # Short surfer (EXIT signal)
                    if hard_sl and hi >= hard_sl:
                        ret = round((entry - hard_sl) / entry * 100, 1)
                        outcome = {'outcome': 'STOPPED_OUT', 'actual_return_pct': ret, 'outcome_date': day.isoformat()}
                    elif ema_today and cl > ema_today:
                        ret = round((entry - cl) / entry * 100, 1)
                        o = 'TARGET_HIT' if ret > 0 else 'STOPPED_OUT'
                        outcome = {'outcome': o, 'actual_return_pct': ret, 'outcome_date': day.isoformat()}
                    elif days_held > hold_days:
                        ret = round((entry - cl) / entry * 100, 1)
                        outcome = {'outcome': 'EXPIRED', 'actual_return_pct': ret, 'outcome_date': day.isoformat()}

            else:
                # ── Breakout/pattern: fixed target + SL ───────────────────────
                target = sig.get('target_price')
                sl = sig.get('stop_loss')

                if is_buy:
                    if target and hi >= target:
                        outcome = {'outcome': 'TARGET_HIT', 'actual_return_pct': round((target - entry) / entry * 100, 1), 'outcome_date': day.isoformat()}
                    elif sl and lo <= sl:
                        outcome = {'outcome': 'STOPPED_OUT', 'actual_return_pct': round((sl - entry) / entry * 100, 1), 'outcome_date': day.isoformat()}
                else:
                    if target and lo <= target:
                        outcome = {'outcome': 'TARGET_HIT', 'actual_return_pct': round((entry - target) / entry * 100, 1), 'outcome_date': day.isoformat()}
                    elif sl and hi >= sl:
                        outcome = {'outcome': 'STOPPED_OUT', 'actual_return_pct': round((entry - sl) / entry * 100, 1), 'outcome_date': day.isoformat()}

                if not outcome and days_held > hold_days:
                    ret = round(((cl - entry) / entry * 100 if is_buy else (entry - cl) / entry * 100), 1)
                    outcome = {'outcome': 'EXPIRED', 'actual_return_pct': ret, 'outcome_date': day.isoformat()}

            if outcome:
                all_signals.append({**sig, **outcome})
            else:
                still_open.append(sig)

        open_signals = still_open

        # ── Detect new signals ────────────────────────────────────────────────
        for symbol, full_df in all_data.items():
            last_idx = full_df['_date_cache'].searchsorted(day, side='right')
            if last_idx < 50:
                continue
            try:
                result = scan_symbol_pure(symbol, full_df.iloc[:last_idx])
                if not result or not result.get('actionable_signals'):
                    continue
                for sig in result['actionable_signals']:
                    pat_base = sig['pattern'].replace(' (W)', '')
                    key = (symbol, pat_base)
                    prev = last_detected.get(key)
                    if prev and (day - prev).days <= DEDUP_WINDOW_DAYS:
                        continue
                    last_detected[key] = day
                    open_signals.append({**sig, 'detected_on': day.isoformat()})
            except Exception:
                pass

        new_today = sum(1 for s in open_signals if s.get('detected_on') == day.isoformat())
        if new_today > 0:
            logger.info("  %s: %d new signals, %d open, %d resolved", day, new_today, len(open_signals), len(all_signals))

        if (day_idx + 1) % 10 == 0:
            logger.info("Progress: %d/%d days (%d signals)", day_idx + 1, len(trading_days), len(all_signals))

    for sig in open_signals:
        all_signals.append({**sig, 'outcome': 'OPEN', 'actual_return_pct': None, 'outcome_date': None})

    logger.info("Backtest complete: %d total signals (%d resolved, %d open)",
                len(all_signals),
                sum(1 for s in all_signals if s.get('outcome') != 'OPEN'),
                len(open_signals))

    _store_and_export(all_signals)


def _store_and_export(signals: list[dict]):
    """Save backtest signals to R2 and export track record."""
    from app.signal_store import save_signals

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
            'outcome': sig.get('outcome', 'OPEN'),
            'actual_return_pct': sig.get('actual_return_pct'),
            'outcome_date': sig.get('outcome_date'),
        })

    if rows:
        save_signals(rows)
        logger.info("Saved %d signals to R2", len(rows))

    # Compute and print summary
    closed = [s for s in signals if s.get('outcome') in ('TARGET_HIT', 'STOPPED_OUT')]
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
    from scripts.refresh_signal_outcomes import _export_track_record_from_list
    _export_track_record_from_list(rows)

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
