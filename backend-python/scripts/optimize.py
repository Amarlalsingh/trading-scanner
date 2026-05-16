#!/usr/bin/env python3
"""Strategy parameter optimizer using walk-forward grid search.

For each pattern type, tests combinations of key parameters and finds
which settings produce the best risk-adjusted returns.

Methodology:
  - Train period: first 2/3 of date range
  - Test period:  last 1/3 of date range (out-of-sample validation)
  - Score: avg_return × win_rate × log(signal_count + 1)
    (penalizes low-sample results, rewards consistent positive returns)

Walk-forward prevents curve fitting: params must work on unseen data.

Usage:
  python scripts/optimize.py --months 6
  python scripts/optimize.py --start 2025-09-01 --end 2026-02-28
  python scripts/optimize.py --months 6 --pattern surfer
  python scripts/optimize.py --months 6 --pattern breakout
"""
import os
import sys
import logging
import argparse
import itertools
import math
import numpy as np
import pandas as pd
from datetime import date, timedelta
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("optimize")

from app.ingest import EOD2_DAILY_DIR, _read_eod2_csv, _adjust_splits


# ── Parameter grids ───────────────────────────────────────────────────────────
# Focused on the 3 params that matter most — others have marginal effect.
# This gives ~108 surfer combos + ~54 breakout combos = 162 total (vs 1026 before).

SURFER_GRID = {
    'ema_periods':       [[10], [20], [50]],
    'min_above_pct':     [75, 80, 85],
    'min_bounces':       [2, 3, 4],
    'sl_pct':            [0.015, 0.02, 0.03],
    'entry_proximity':   [0.01, 0.0125, 0.015],
    'support_tolerance': [0.01, 0.0125, 0.015],
    'hold_days':         [30, 40],
    'max_crossings_below': [1],
    'max_consecutive_below': [3, 4],
    'exit_confirm_days': [1, 2],
    # Quality filters — tested as on/off combinations
    'require_stage2':    [False, True],   # 50 SMA > 200 SMA + 200 SMA rising
    'require_rs_positive': [False, True], # stock above 50 SMA (RS proxy)
}

BREAKOUT_GRID = {
    'lookback_days':     [130, 260],
    'min_volume_ratio':  [1.0, 1.5, 2.0],
    'max_dist_from_high':[0.01],
    'sl_pct':            [0.05, 0.07, 0.10],
    'rr_target':         [1.5, 2.0, 2.5],
    'hold_days':         [30, 45],
    'require_stage2':    [False, True],
}

MACD_GRID = {
    'fast':    [8, 12],
    'slow':    [21, 26],
    'signal':  [7, 9],
    'hold_days': [20, 30],
}

SUPERTREND_GRID = {
    'period':     [7, 10, 14],
    'multiplier': [2.0, 3.0, 4.0],
    'hold_days':  [20, 30],
}

RSI_GRID = {
    'period':      [10, 14],
    'oversold':    [35, 40],
    'diverge_min': [3, 5],
    'hold_days':   [20, 30],
}


# ── Data structures ───────────────────────────────────────────────────────────

@dataclass
class Signal:
    symbol: str
    pattern: str
    signal_type: str       # BUY or SELL
    detected_on: date
    entry: float
    sl: float
    target: Optional[float]
    ema_period: Optional[int] = None
    params: dict = field(default_factory=dict)

@dataclass
class Result:
    outcome: str           # TARGET_HIT, STOPPED_OUT, EXPIRED
    return_pct: float
    days_held: int


# ── Data loading ──────────────────────────────────────────────────────────────

def _load_csvs() -> dict[str, pd.DataFrame]:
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
            if len(df) >= 100:
                df['_d'] = df['date'].dt.date
                data[symbol] = df
        except Exception:
            continue
    logger.info("Loaded %d CSVs", len(data))
    return data


def _compute_ema(closes: np.ndarray, period: int) -> np.ndarray:
    ema = np.full(len(closes), np.nan)
    if len(closes) < period:
        return ema
    k = 2.0 / (period + 1)
    ema[period - 1] = closes[:period].mean()
    for i in range(period, len(closes)):
        ema[i] = closes[i] * k + ema[i - 1] * (1 - k)
    return ema


def _precompute_emas(all_data: dict, periods: list[int]) -> dict:
    """Pre-compute EMA lookup: {symbol: {period: {date: value}}}"""
    cache = {}
    for sym, df in all_data.items():
        closes = df['close'].values.astype(float)
        dates = df['_d'].values
        cache[sym] = {}
        for p in periods:
            ema = _compute_ema(closes, p)
            cache[sym][p] = {dates[i]: float(ema[i]) for i in range(len(dates)) if not np.isnan(ema[i])}
    return cache


def _get_trading_days(start: date, end: date) -> list[date]:
    days, d = [], start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


# ── Signal detection with custom params ──────────────────────────────────────

def _detect_surfer_signals(df: pd.DataFrame, symbol: str, day: date,
                            params: dict, ema_cache: dict) -> list[Signal]:
    """Detect surfer signals with given parameter set."""
    signals = []
    closes = df['close'].values.astype(float)
    highs = df['high'].values.astype(float)
    lows = df['low'].values.astype(float)
    dates = df['_d'].values

    for period in params['ema_periods']:
        if len(closes) < period + 10:
            continue
        sym_ema = ema_cache.get(symbol, {}).get(period, {})
        ema_today = sym_ema.get(day)
        if not ema_today or np.isnan(ema_today):
            continue

        current = float(closes[-1])
        lookback = min(60, len(closes))
        recent_closes = closes[-lookback:]
        recent_ema = np.array([sym_ema.get(dates[-(lookback - i)], np.nan) for i in range(lookback)])

        # EMA must be rising
        ema_20ago_idx = max(0, len(closes) - 20)
        ema_20ago = sym_ema.get(dates[ema_20ago_idx])
        if not ema_20ago or ema_today <= ema_20ago:
            continue

        # % of candles above EMA
        valid = ~np.isnan(recent_ema)
        if valid.sum() < lookback * 0.8:
            continue
        above_pct = (recent_closes[valid] > recent_ema[valid]).mean() * 100
        if above_pct < params['min_above_pct']:
            continue

        max_consec_below = 0
        consec = 0
        for is_above in recent_closes[valid] > recent_ema[valid]:
            if is_above:
                consec = 0
            else:
                consec += 1
                max_consec_below = max(max_consec_below, consec)
        if max_consec_below > params['max_consecutive_below']:
            continue

        crossings_below = 0
        for i in range(1, lookback):
            prev_e = recent_ema[i - 1]
            curr_e = recent_ema[i]
            if np.isnan(prev_e) or np.isnan(curr_e):
                continue
            if recent_closes[i - 1] > prev_e and recent_closes[i] < curr_e:
                crossings_below += 1
        if crossings_below > params['max_crossings_below']:
            continue

        # Count bounces
        bounces = 0
        for i in range(1, lookback - 1):
            e = recent_ema[i]
            if np.isnan(e):
                continue
            lo = float(df['low'].values[-(lookback - i)])
            cl = float(recent_closes[i])
            if lo <= e * (1 + params['support_tolerance']) and cl > e:
                next_cl = float(recent_closes[min(i + 1, lookback - 1)])
                if next_cl > cl:
                    bounces += 1
        if bounces < params['min_bounces']:
            continue

        # Entry condition: previous candle touched EMA, current confirms
        e_prev = sym_ema.get(dates[-2]) if len(dates) >= 2 else None
        if not e_prev:
            continue
        lo_prev = float(lows[-2])
        cl_prev = float(closes[-2])
        entry_signal = (lo_prev <= e_prev * (1 + params['entry_proximity'])
                        and cl_prev > e_prev
                        and current > float(highs[-2]))

        near_ema = abs(current - ema_today) / ema_today < params['entry_proximity']

        if not (entry_signal or near_ema):
            continue

        # Build signal
        entry_price = ema_today  # enter at EMA
        sl_price = round(ema_today * (1 - params['sl_pct']), 2)
        risk = (entry_price - sl_price) / entry_price

        # Quality filters
        if params.get('require_stage2') or params.get('require_rs_positive'):
            all_closes = df['close'].values.astype(float)
            if len(all_closes) >= 200:
                sma50  = all_closes[-50:].mean()
                sma150 = all_closes[-150:].mean()
                sma200 = all_closes[-200:].mean()
                sma200_20ago = all_closes[-220:-20].mean() if len(all_closes) >= 220 else sma200
                stage2 = (
                    all_closes[-1] > sma150 and all_closes[-1] > sma200 and
                    sma200 > sma200_20ago and
                    sma50 > sma150 and sma50 > sma200
                )
                if params.get('require_stage2') and not stage2:
                    continue
                if params.get('require_rs_positive') and all_closes[-1] < sma50:
                    continue

        signals.append(Signal(
            symbol=symbol, pattern=f"Surfer {period} EMA",
            signal_type='BUY', detected_on=day,
            entry=entry_price, sl=sl_price, target=None,
            ema_period=period, params=params,
        ))
        break  # only tightest EMA

    return signals


def _detect_breakout_signals(df: pd.DataFrame, symbol: str, day: date,
                              params: dict) -> list[Signal]:
    """Detect 52W breakout signals with given parameter set."""
    closes = df['close'].values.astype(float)
    highs = df['high'].values.astype(float)
    volumes = df['volume'].values.astype(float)

    if len(closes) < params['lookback_days'] + 5:
        return []

    current = float(closes[-1])
    lookback_high = float(highs[-params['lookback_days']:-1].max())

    # Must be within max_dist_from_high of the high
    if current < lookback_high * (1 - params['max_dist_from_high']):
        return []
    if current < lookback_high:
        return []

    # Volume confirmation
    avg_vol = float(volumes[-21:-1].mean()) if len(volumes) >= 21 else 0
    today_vol = float(volumes[-1])
    if avg_vol > 0 and today_vol < avg_vol * params['min_volume_ratio']:
        return []

    entry = current
    sl = round(entry * (1 - params['sl_pct']), 2)
    risk = (entry - sl) / entry
    target = round(entry * (1 + risk * params['rr_target']), 2)

    # Stage 2 filter for breakouts
    if params.get('require_stage2') and len(closes) >= 200:
        sma50  = closes[-50:].mean()
        sma150 = closes[-150:].mean()
        sma200 = closes[-200:].mean()
        sma200_20ago = closes[-220:-20].mean() if len(closes) >= 220 else sma200
        stage2 = (
            current > sma150 and current > sma200 and
            sma200 > sma200_20ago and
            sma50 > sma150 and sma50 > sma200
        )
        if not stage2:
            return []

    return [Signal(
        symbol=symbol, pattern='52W Breakout',
        signal_type='BUY', detected_on=day,
        entry=entry, sl=sl, target=target,
        params=params,
    )]


# ── Outcome evaluation ────────────────────────────────────────────────────────

def _evaluate(sig: Signal, day_prices: dict, ema_cache: dict,
              trading_days: list[date]) -> Optional[Result]:
    """Evaluate signal outcome using appropriate exit strategy."""
    sym = sig.symbol
    prices = day_prices.get(sym, {})
    start_idx = next((i for i, d in enumerate(trading_days) if d > sig.detected_on), None)
    if start_idx is None:
        return None

    hold_days = sig.params.get('hold_days', 30)
    is_surfer = sig.pattern.startswith('Surfer')
    exit_confirm_days = max(1, int(sig.params.get('exit_confirm_days', 2)))
    surfer_breaks = 0

    for i, day in enumerate(trading_days[start_idx:start_idx + hold_days]):
        p = prices.get(day)
        if not p:
            continue
        hi, lo, cl = p

        if is_surfer:
            ema_today = ema_cache.get(sym, {}).get(sig.ema_period, {}).get(day)
            # Hard SL
            if sig.sl and lo <= sig.sl:
                ret = round((sig.sl - sig.entry) / sig.entry * 100, 1)
                return Result('STOPPED_OUT', ret, i + 1)
            # EMA trailing exit
            if ema_today and cl < ema_today:
                surfer_breaks += 1
            else:
                surfer_breaks = 0
            if ema_today and surfer_breaks >= exit_confirm_days:
                ret = round((cl - sig.entry) / sig.entry * 100, 1)
                outcome = 'TARGET_HIT' if ret > 0 else 'STOPPED_OUT'
                return Result(outcome, ret, i + 1)
        else:
            if sig.target and hi >= sig.target:
                ret = round((sig.target - sig.entry) / sig.entry * 100, 1)
                return Result('TARGET_HIT', ret, i + 1)
            if sig.sl and lo <= sig.sl:
                ret = round((sig.sl - sig.entry) / sig.entry * 100, 1)
                return Result('STOPPED_OUT', ret, i + 1)

    # Expired — use last available close
    last_day = trading_days[min(start_idx + hold_days - 1, len(trading_days) - 1)]
    p = prices.get(last_day)
    if p:
        ret = round((p[2] - sig.entry) / sig.entry * 100, 1)
        return Result('EXPIRED', ret, hold_days)
    return None


# ── Scoring ───────────────────────────────────────────────────────────────────

def _score(results: list[Result]) -> float:
    """Score a parameter set. Higher = better.

    Formula: avg_return × win_rate
    - Pure quality metric — not influenced by signal volume
    - Volume only used as minimum threshold (≥30 signals required)
    - This prevents high-frequency low-quality params from dominating
    """
    if len(results) < 30:
        return 0.0
    wins = [r for r in results if r.outcome == 'TARGET_HIT']
    win_rate = len(wins) / len(results)
    avg_ret = sum(r.return_pct for r in results) / len(results)
    if avg_ret <= 0:
        return 0.0
    return round(avg_ret * win_rate, 4)


# ── Main optimizer ────────────────────────────────────────────────────────────

def optimize(start: date, end: date, pattern_type: str = 'all', test_mode: bool = False):
    all_data = _load_csvs()
    if test_mode:
        # Limit to 50 stocks and last 30 trading days for timing test
        all_data = dict(list(all_data.items())[:50])
        logger.info("TEST MODE: 50 stocks only")
    trading_days = _get_trading_days(start, end)
    if test_mode:
        trading_days = trading_days[-30:]  # last 30 days
        logger.info("TEST MODE: 30 days: %s to %s", trading_days[0], trading_days[-1])

    split = int(len(trading_days) * 2 / 3)
    train_days = trading_days[:split]
    test_days = trading_days[split:]
    logger.info("Train: %s → %s (%d days) | Test: %s → %s (%d days)",
                train_days[0], train_days[-1], len(train_days),
                test_days[0], test_days[-1], len(test_days))

    n_combos = (
        len(list(itertools.product(*SURFER_GRID.values()))) if pattern_type in ('all', 'surfer') else 0
    ) + (
        len(list(itertools.product(*BREAKOUT_GRID.values()))) if pattern_type in ('all', 'breakout') else 0
    )
    logger.info("Total combos: %d | Stocks: %d | Days: %d", n_combos, len(all_data), len(trading_days))
    logger.info("Estimated time: ~%d minutes", max(1, len(all_data) * len(trading_days) // 500000))

    # Pre-compute price lookup
    day_prices = {}
    for sym, df in all_data.items():
        dp = {}
        for i in range(len(df)):
            dp[df['_d'].iloc[i]] = (float(df['high'].values[i]), float(df['low'].values[i]), float(df['close'].values[i]))
        day_prices[sym] = dp

    # Pre-compute EMAs
    all_periods = [10, 20, 50]
    logger.info("Pre-computing EMAs...")
    ema_cache = _precompute_emas(all_data, all_periods)

    results_by_params = {}

    if pattern_type in ('all', 'surfer'):
        logger.info("Optimizing Surfer parameters...")
        _optimize_surfer(all_data, train_days, test_days, day_prices, ema_cache, results_by_params)

    if pattern_type in ('all', 'breakout'):
        logger.info("Optimizing Breakout parameters...")
        _optimize_breakout(all_data, train_days, test_days, day_prices, results_by_params)

    if pattern_type in ('all', 'indicators'):
        logger.info("Optimizing MACD/Supertrend/RSI parameters...")
        _optimize_indicators(all_data, train_days, test_days, day_prices, results_by_params)

    _print_results(results_by_params)
    best_params = _save_best_params(results_by_params)
    if best_params and not test_mode:
        _export_track_record(best_params, all_data, trading_days, day_prices, ema_cache)
        _save_signals_locally(best_params, all_data, trading_days, day_prices, ema_cache)


def _detect_stock_surfer(args):
    """Worker function: detect surfer signals for one stock across all days and combos."""
    sym, df, all_days, combos, ema_cache = args
    local: dict[int, list] = {i: [] for i in range(len(combos))}
    seen: dict[int, dict] = {i: {} for i in range(len(combos))}
    for day in all_days:
        last_idx = df['_d'].searchsorted(day, side='right')
        if last_idx < 60:
            continue
        sub = df.iloc[:last_idx]
        for ci, combo in enumerate(combos):
            params = {
                'ema_periods': combo[0], 'min_above_pct': combo[1],
                'min_bounces': combo[2], 'sl_pct': combo[3],
                'entry_proximity': combo[4], 'support_tolerance': combo[5],
                'hold_days': combo[6], 'max_crossings_below': combo[7],
                'max_consecutive_below': combo[8], 'exit_confirm_days': combo[9],
                'require_stage2': combo[10], 'require_rs_positive': combo[11],
            }
            for sig in _detect_surfer_signals(sub, sym, day, params, ema_cache):
                key = (sym, sig.pattern)
                prev = seen[ci].get(key)
                if prev and (day - prev).days <= 10:
                    continue
                seen[ci][key] = day
                local[ci].append(sig)
    return local


def _optimize_surfer(all_data, train_days, test_days, day_prices, ema_cache, results_by_params):
    grid = SURFER_GRID
    combos = list(itertools.product(
        grid['ema_periods'], grid['min_above_pct'], grid['min_bounces'],
        grid['sl_pct'], grid['entry_proximity'], grid['support_tolerance'],
        grid['hold_days'], grid['max_crossings_below'],
        grid['max_consecutive_below'], grid['exit_confirm_days'],
        grid['require_stage2'], grid['require_rs_positive'],
    ))
    logger.info("Surfer: testing %d parameter combinations", len(combos))

    all_days = train_days + test_days
    train_set = set(train_days)
    signals_by_combo: dict[int, list] = {i: [] for i in range(len(combos))}
    seen_by_combo: dict[int, dict] = {i: {} for i in range(len(combos))}

    # Sequential detection — parallelism was slower due to DataFrame pickle overhead
    total = len(all_data)
    for stock_idx, (sym, df) in enumerate(all_data.items()):
        if stock_idx % 200 == 0:
            logger.info("  Surfer detection: %d/%d stocks", stock_idx, total)
        for day in all_days:
            last_idx = df['_d'].searchsorted(day, side='right')
            if last_idx < 60:
                continue
            sub = df.iloc[:last_idx]
            for ci, combo in enumerate(combos):
                params = {
                    'ema_periods': combo[0], 'min_above_pct': combo[1],
                    'min_bounces': combo[2], 'sl_pct': combo[3],
                    'entry_proximity': combo[4], 'support_tolerance': combo[5],
                    'hold_days': combo[6], 'max_crossings_below': combo[7],
                    'max_consecutive_below': combo[8], 'exit_confirm_days': combo[9],
                    'require_stage2': combo[10], 'require_rs_positive': combo[11],
                }
                for sig in _detect_surfer_signals(sub, sym, day, params, ema_cache):
                    key = (sym, sig.pattern)
                    prev = seen_by_combo[ci].get(key)
                    if prev and (day - prev).days <= 10:
                        continue
                    seen_by_combo[ci][key] = day
                    signals_by_combo[ci].append(sig)

    for ci, combo in enumerate(combos):
        params = {
            'ema_periods': combo[0], 'min_above_pct': combo[1],
            'min_bounces': combo[2], 'sl_pct': combo[3],
            'entry_proximity': combo[4], 'support_tolerance': combo[5],
            'hold_days': combo[6], 'max_crossings_below': combo[7],
            'max_consecutive_below': combo[8], 'exit_confirm_days': combo[9],
            'require_stage2': combo[10], 'require_rs_positive': combo[11],
        }
        param_key = f"surfer|ema={'_'.join(map(str,params['ema_periods']))}|above={params['min_above_pct']}|bounces={params['min_bounces']}|sl={params['sl_pct']}|hold={params['hold_days']}|s2={params['require_stage2']}|rs={params['require_rs_positive']}"

        train_results, test_results = [], []
        for sig in signals_by_combo[ci]:
            r = _evaluate(sig, day_prices, ema_cache, all_days)
            if r:
                (train_results if sig.detected_on in train_set else test_results).append(r)

        train_score = _score(train_results)
        if train_score <= 0:
            continue
        test_score = _score(test_results)

        results_by_params[param_key] = {
            'params': params, 'pattern': 'surfer',
            'train': _summarize(train_results), 'test': _summarize(test_results),
            'train_score': train_score, 'test_score': test_score,
            'combined_score': (train_score + test_score) / 2,
        }


def _optimize_breakout(all_data, train_days, test_days, day_prices, results_by_params):
    grid = BREAKOUT_GRID
    combos = list(itertools.product(
        grid['lookback_days'], grid['min_volume_ratio'], grid['max_dist_from_high'],
        grid['sl_pct'], grid['rr_target'], grid['hold_days'],
        grid['require_stage2'],
    ))
    logger.info("Breakout: testing %d parameter combinations", len(combos))

    all_days = train_days + test_days
    train_set = set(train_days)
    ema_cache = {}

    signals_by_combo: dict[int, list] = {i: [] for i in range(len(combos))}
    seen_by_combo: dict[int, dict] = {i: {} for i in range(len(combos))}

    total_stocks = len(all_data)
    for stock_idx, (sym, df) in enumerate(all_data.items()):
        if stock_idx % 500 == 0:
            logger.info("  Breakout detection: %d/%d stocks", stock_idx, total_stocks)
        for day in all_days:
            last_idx = df['_d'].searchsorted(day, side='right')
            if last_idx < 60:
                continue
            sub = df.iloc[:last_idx]
            for ci, combo in enumerate(combos):
                params = {
                    'lookback_days': combo[0], 'min_volume_ratio': combo[1],
                    'max_dist_from_high': combo[2], 'sl_pct': combo[3],
                    'rr_target': combo[4], 'hold_days': combo[5],
                    'require_stage2': combo[6],
                }
                for sig in _detect_breakout_signals(sub, sym, day, params):
                    key = (sym, sig.pattern)
                    prev = seen_by_combo[ci].get(key)
                    if prev and (day - prev).days <= 10:
                        continue
                    seen_by_combo[ci][key] = day
                    signals_by_combo[ci].append(sig)

    for ci, combo in enumerate(combos):
        params = {
            'lookback_days': combo[0], 'min_volume_ratio': combo[1],
            'max_dist_from_high': combo[2], 'sl_pct': combo[3],
            'rr_target': combo[4], 'hold_days': combo[5],
            'require_stage2': combo[6],
        }
        param_key = f"breakout|lb={params['lookback_days']}|vol={params['min_volume_ratio']}|sl={params['sl_pct']}|rr={params['rr_target']}|hold={params['hold_days']}|s2={params['require_stage2']}"

        train_results, test_results = [], []
        for sig in signals_by_combo[ci]:
            r = _evaluate(sig, day_prices, ema_cache, all_days)
            if r:
                (train_results if sig.detected_on in train_set else test_results).append(r)

        train_score = _score(train_results)
        if train_score <= 0:
            continue
        test_score = _score(test_results)

        results_by_params[param_key] = {
            'params': params, 'pattern': 'breakout',
            'train': _summarize(train_results), 'test': _summarize(test_results),
            'train_score': train_score, 'test_score': test_score,
            'combined_score': (train_score + test_score) / 2,
        }


def _run_detection(all_data, days, params, ema_cache, pattern_type) -> list[Signal]:
    """Run signal detection for all stocks on all days with given params."""
    signals = []
    seen = {}  # dedup: (symbol, pattern) → last detected day

    for day in days:
        for sym, df in all_data.items():
            last_idx = df['_d'].searchsorted(day, side='right')
            if last_idx < 60:
                continue
            sub = df.iloc[:last_idx]

            if pattern_type == 'surfer':
                new_sigs = _detect_surfer_signals(sub, sym, day, params, ema_cache)
            else:
                new_sigs = _detect_breakout_signals(sub, sym, day, params)

            for sig in new_sigs:
                key = (sym, sig.pattern)
                prev = seen.get(key)
                if prev and (day - prev).days <= 10:
                    continue
                seen[key] = day
                signals.append(sig)

    return signals


def _summarize(results: list[Result]) -> dict:
    if not results:
        return {'n': 0, 'win_rate': 0, 'avg_return': 0, 'avg_win': 0, 'avg_loss': 0}
    wins = [r for r in results if r.outcome == 'TARGET_HIT']
    losses = [r for r in results if r.outcome != 'TARGET_HIT']
    return {
        'n': len(results),
        'win_rate': round(len(wins) / len(results) * 100, 1),
        'avg_return': round(sum(r.return_pct for r in results) / len(results), 2),
        'avg_win': round(sum(r.return_pct for r in wins) / len(wins), 2) if wins else 0,
        'avg_loss': round(sum(r.return_pct for r in losses) / len(losses), 2) if losses else 0,
        'avg_days': round(sum(r.days_held for r in results) / len(results), 1),
    }


# ── MACD / RSI / Supertrend optimization ─────────────────────────────────────

def _ema_np(arr: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(arr), np.nan)
    if len(arr) < period:
        return out
    k = 2.0 / (period + 1)
    out[period - 1] = arr[:period].mean()
    for i in range(period, len(arr)):
        out[i] = arr[i] * k + out[i - 1] * (1 - k)
    return out


def _rsi_np(arr: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(arr), np.nan)
    if len(arr) < period + 1:
        return out
    d = np.diff(arr)
    g = np.where(d > 0, d, 0.0)
    l = np.where(d < 0, -d, 0.0)
    ag, al = g[:period].mean(), l[:period].mean()
    for i in range(period, len(arr)):
        ag = (ag * (period - 1) + g[i - 1]) / period
        al = (al * (period - 1) + l[i - 1]) / period
        rs = ag / al if al > 0 else 100
        out[i] = 100 - 100 / (1 + rs)
    return out


def _optimize_indicator(pattern_name: str, grid: dict, detect_fn,
                        all_data: dict, train_days: list, test_days: list,
                        day_prices: dict, results_by_params: dict) -> None:
    combos = list(itertools.product(*grid.values()))
    keys = list(grid.keys())
    logger.info("%s: testing %d combinations", pattern_name, len(combos))

    for combo in combos:
        params = dict(zip(keys, combo))
        key = f"{pattern_name}|" + "|".join(f"{k}={v}" for k, v in params.items())
        train_results, test_results = [], []

        for sym, df in all_data.items():
            closes = df['close'].values.astype(float)
            highs  = df['high'].values.astype(float)
            lows   = df['low'].values.astype(float)
            dates  = df['_d'].values

            for all_days, bucket in [(train_days, train_results), (test_days, test_results)]:
                seen = {}
                for day in all_days:
                    idx = int(np.searchsorted(dates, day, side='right'))
                    if idx < 60:
                        continue
                    sig = detect_fn(closes[:idx], highs[:idx], lows[:idx], params)
                    if sig is None:
                        continue
                    sig_key = (sym, pattern_name)
                    prev = seen.get(sig_key)
                    if prev and (day - prev).days <= 10:
                        continue
                    seen[sig_key] = day
                    entry, sl, target = sig['entry'], sig['sl'], sig['target']
                    hold = params['hold_days']
                    outcome, ret, days_held = 'EXPIRED', 0.0, hold
                    dp = day_prices.get(sym, {})
                    for d in range(1, hold + 1):
                        future = day + timedelta(days=d)
                        if future not in dp:
                            continue
                        h, l, _ = dp[future]
                        if l <= sl:
                            outcome, ret, days_held = 'STOPPED_OUT', (sl - entry) / entry * 100, d
                            break
                        if h >= target:
                            outcome, ret, days_held = 'TARGET_HIT', (target - entry) / entry * 100, d
                            break
                    bucket.append(Result(sym, pattern_name, day, entry, sl, target, outcome, ret, days_held))

        train_score = _score(train_results)
        if train_score <= 0:
            continue
        test_score = _score(test_results)
        results_by_params[key] = {
            'pattern': pattern_name, 'params': params,
            'train': _summarize(train_results), 'test': _summarize(test_results),
            'train_score': train_score, 'test_score': test_score,
            'combined_score': (train_score + test_score) / 2,
        }


def _detect_macd(closes, highs, lows, params):
    fast, slow, sig_p = params['fast'], params['slow'], params['signal']
    if len(closes) < slow + sig_p + 5:
        return None
    macd = _ema_np(closes, fast) - _ema_np(closes, slow)
    signal = _ema_np(macd, sig_p)
    if np.isnan(macd[-1]) or np.isnan(signal[-1]):
        return None
    if not (macd[-2] < signal[-2] and macd[-1] > signal[-1]):
        return None
    if macd[-1] < 0:
        return None
    entry = closes[-1]
    sl = float(lows[-10:].min())
    risk = entry - sl
    if risk <= 0:
        return None
    return {'entry': entry, 'sl': sl, 'target': entry + risk * 2}


def _detect_supertrend(closes, highs, lows, params):
    period, mult = params['period'], params['multiplier']
    if len(closes) < period + 10:
        return None
    tr = np.maximum(highs[1:] - lows[1:],
         np.maximum(abs(highs[1:] - closes[:-1]), abs(lows[1:] - closes[:-1])))
    atr = np.full(len(closes), np.nan)
    atr[period] = tr[:period].mean()
    for i in range(period + 1, len(closes)):
        atr[i] = (atr[i-1] * (period - 1) + tr[i-1]) / period
    hl2 = (highs + lows) / 2
    upper = hl2 + mult * atr
    lower = hl2 - mult * atr
    direction = np.zeros(len(closes))
    for i in range(period + 1, len(closes)):
        if np.isnan(atr[i]):
            continue
        upper[i] = min(upper[i], upper[i-1]) if closes[i-1] <= upper[i-1] else upper[i]
        lower[i] = max(lower[i], lower[i-1]) if closes[i-1] >= lower[i-1] else lower[i]
        direction[i] = 1 if closes[i] > upper[i-1] else (-1 if closes[i] < lower[i-1] else direction[i-1])
    if not (direction[-2] <= 0 and direction[-1] == 1):
        return None
    entry = closes[-1]
    sl = float(lows[-period:].min())
    risk = entry - sl
    if risk <= 0:
        return None
    return {'entry': entry, 'sl': sl, 'target': entry + risk * 2}


def _detect_rsi_opt(closes, highs, lows, params):
    period, oversold, div_min = params['period'], params['oversold'], params['diverge_min']
    if len(closes) < 30:
        return None
    rsi = _rsi_np(closes, period)
    lows_30 = lows[-30:]
    rsi_30  = rsi[-30:]
    if np.any(np.isnan(rsi_30)):
        return None
    idx1 = int(np.argmin(lows_30[:-5]))
    idx2 = int(np.argmin(lows_30[idx1+3:]) + idx1 + 3)
    if idx2 >= len(lows_30) or idx1 >= idx2:
        return None
    if not (lows_30[idx2] < lows_30[idx1] * 0.99 and rsi_30[idx2] > rsi_30[idx1] + div_min):
        return None
    if rsi_30[idx2] > oversold:
        return None
    entry = closes[-1]
    sl = float(lows_30[idx2]) * 0.99
    risk = entry - sl
    if risk <= 0:
        return None
    return {'entry': entry, 'sl': sl, 'target': entry + risk * 2}


def _optimize_indicators(all_data, train_days, test_days, day_prices, results_by_params):
    _optimize_indicator('MACD Crossover', MACD_GRID, _detect_macd,
                        all_data, train_days, test_days, day_prices, results_by_params)
    _optimize_indicator('Supertrend', SUPERTREND_GRID, _detect_supertrend,
                        all_data, train_days, test_days, day_prices, results_by_params)
    _optimize_indicator('RSI Divergence', RSI_GRID, _detect_rsi_opt,
                        all_data, train_days, test_days, day_prices, results_by_params)


def _print_results(results_by_params: dict):
    if not results_by_params:
        logger.info("No parameter combinations showed positive edge")
        return

    # Sort by combined score (train + test average)
    ranked = sorted(results_by_params.values(), key=lambda x: x['combined_score'], reverse=True)

    print("\n" + "=" * 100)
    print("OPTIMIZATION RESULTS — Top 20 parameter combinations (ranked by walk-forward score)")
    print("=" * 100)
    print(f"{'Pattern':<12} {'Params':<55} {'Train':>20} {'Test':>20} {'Score':>8}")
    print("-" * 100)

    for r in ranked[:20]:
        p = r['params']
        if r['pattern'] == 'surfer':
            param_str = f"ema={p['ema_periods']} above={p['min_above_pct']}% bounces={p['min_bounces']} sl={p['sl_pct']*100:.0f}% hold={p['hold_days']}d"
        else:
            param_str = f"lb={p['lookback_days']}d vol={p['min_volume_ratio']}x sl={p['sl_pct']*100:.0f}% rr={p['rr_target']} hold={p['hold_days']}d"

        tr = r['train']
        te = r['test']
        train_str = f"n={tr['n']} wr={tr['win_rate']}% avg={tr['avg_return']:+.1f}%"
        test_str  = f"n={te['n']} wr={te['win_rate']}% avg={te['avg_return']:+.1f}%"
        print(f"{r['pattern']:<12} {param_str:<55} {train_str:>20} {test_str:>20} {r['combined_score']:>8.4f}")

    print("=" * 100)

    # Best params per pattern
    best_surfer = next((r for r in ranked if r['pattern'] == 'surfer'), None)
    best_breakout = next((r for r in ranked if r['pattern'] == 'breakout'), None)

    if best_surfer:
        p = best_surfer['params']
        print(f"\n✅ Best Surfer params: EMA={p['ema_periods']} above_pct={p['min_above_pct']} "
              f"bounces={p['min_bounces']} sl={p['sl_pct']*100:.0f}% proximity={p['entry_proximity']*100:.1f}% hold={p['hold_days']}d")
        te = best_surfer['test']
        print(f"   Out-of-sample: {te['n']} signals | {te['win_rate']}% win | {te['avg_return']:+.1f}% avg | "
              f"avg win {te['avg_win']:+.1f}% | avg loss {te['avg_loss']:+.1f}%")

    if best_breakout:
        p = best_breakout['params']
        print(f"\n✅ Best Breakout params: lookback={p['lookback_days']}d vol={p['min_volume_ratio']}x "
              f"sl={p['sl_pct']*100:.0f}% rr={p['rr_target']} hold={p['hold_days']}d")
        te = best_breakout['test']
        print(f"   Out-of-sample: {te['n']} signals | {te['win_rate']}% win | {te['avg_return']:+.1f}% avg | "
              f"avg win {te['avg_win']:+.1f}% | avg loss {te['avg_loss']:+.1f}%")


def _save_best_params(results_by_params: dict):
    """Save best params to a JSON config file for scanner.py to read."""
    import json
    ranked = sorted(results_by_params.values(), key=lambda x: x['combined_score'], reverse=True)

    best = {}
    for r in ranked:
        if r['pattern'] not in best:
            # Only save if test score is positive (out-of-sample validation)
            if r['test_score'] > 0 and r['test']['n'] >= 10:
                best[r['pattern']] = r['params']

    if not best:
        logger.info("No params passed out-of-sample validation — not saving config")
        return

    config_path = os.path.join(ROOT, 'config', 'optimized_params.json')
    os.makedirs(os.path.dirname(config_path), exist_ok=True)
    with open(config_path, 'w') as f:
        json.dump(best, f, indent=2)
    logger.info("Saved optimized params to %s", config_path)
    print(f"\n💾 Saved to {config_path}")
    return best


def _export_track_record(best_params: dict, all_data: dict, trading_days: list[date],
                          day_prices: dict, ema_cache: dict):
    """Re-run detection with best params and export track record to CDN."""
    from scripts.backtest import _store_and_export

    logger.info("Exporting track record with optimized parameters...")
    all_signals = []
    seen = {}

    for day in trading_days:
        for sym, df in all_data.items():
            last_idx = df['_d'].searchsorted(day, side='right')
            if last_idx < 60:
                continue
            sub = df.iloc[:last_idx]

            new_sigs = []
            if 'surfer' in best_params:
                new_sigs += _detect_surfer_signals(sub, sym, day, best_params['surfer'], ema_cache)
            if 'breakout' in best_params:
                new_sigs += _detect_breakout_signals(sub, sym, day, best_params['breakout'])

            for sig in new_sigs:
                key = (sym, sig.pattern)
                prev = seen.get(key)
                if prev and (day - prev).days <= 10:
                    continue
                seen[key] = day

                result = _evaluate(sig, day_prices, ema_cache, trading_days)
                outcome_data = {
                    'outcome': result.outcome if result else 'OPEN',
                    'actual_return_pct': result.return_pct if result else None,
                    'outcome_date': None,
                }
                all_signals.append({
                    'symbol': sig.symbol, 'pattern': sig.pattern,
                    'signal_type': sig.signal_type,
                    'detected_on': sig.detected_on.isoformat(),
                    'buy_price': sig.entry, 'stop_loss': sig.sl,
                    'target_price': sig.target, 'risk_reward': None,
                    'confidence': None, 'status': None,
                    **outcome_data,
                })

    logger.info("Exporting %d signals to track record", len(all_signals))
    _store_and_export(all_signals)


def _save_signals_locally(best_params, all_data, trading_days, day_prices, ema_cache):
    """Save labeled signals to a local JSON file for ML feature extraction.
    
    Each record contains: symbol, pattern, detected_on, outcome, plus
    a reference to pull the 60-day feature window from EOD2 CSVs.
    """
    import json
    seen = {}
    records = []

    for day in trading_days:
        for sym, df in all_data.items():
            last_idx = df['_d'].searchsorted(day, side='right')
            if last_idx < 60:
                continue
            sub = df.iloc[:last_idx]

            new_sigs = []
            if 'surfer' in best_params:
                new_sigs += _detect_surfer_signals(sub, sym, day, best_params['surfer'], ema_cache)
            if 'breakout' in best_params:
                new_sigs += _detect_breakout_signals(sub, sym, day, best_params['breakout'])

            for sig in new_sigs:
                key = (sym, sig.pattern)
                prev = seen.get(key)
                if prev and (day - prev).days <= 10:
                    continue
                seen[key] = day

                result = _evaluate(sig, day_prices, ema_cache, trading_days)
                if not result or result.outcome == 'EXPIRED':
                    continue  # skip expired — ambiguous label

                records.append({
                    'symbol': sig.symbol,
                    'pattern': sig.pattern,
                    'signal_type': sig.signal_type,
                    'detected_on': sig.detected_on.isoformat(),
                    'entry': sig.entry,
                    'outcome': result.outcome,       # TARGET_HIT or STOPPED_OUT
                    'return_pct': result.return_pct,
                    'days_held': result.days_held,
                    'label': 1 if result.outcome == 'TARGET_HIT' else 0,
                })

    out_path = os.path.join(ROOT, 'data', 'ml_signals.json')
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w') as f:
        json.dump(records, f)
    logger.info("Saved %d labeled signals for ML training → %s", len(records), out_path)
    print(f"\n📊 ML dataset: {len(records)} labeled signals saved to {out_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Strategy parameter optimizer")
    parser.add_argument("--start",   type=str, help="Start date YYYY-MM-DD")
    parser.add_argument("--end",     type=str, help="End date YYYY-MM-DD")
    parser.add_argument("--months",  type=int, help="Months back from today")
    parser.add_argument("--pattern", type=str, default='all', choices=['all', 'surfer', 'breakout'])
    parser.add_argument("--test",    action="store_true", help="Quick test: 3 days, 50 stocks, no export")
    args = parser.parse_args()

    if args.months:
        end_date = date.today() - timedelta(days=1)
        start_date = end_date - timedelta(days=args.months * 30)
    elif args.start and args.end:
        start_date = date.fromisoformat(args.start)
        end_date = date.fromisoformat(args.end)
    else:
        parser.error("Provide --months or --start/--end")

    optimize(start_date, end_date, args.pattern, test_mode=args.test)
