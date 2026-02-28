#!/usr/bin/env python3
"""Feature extraction for ML model training.

Reads labeled signals from data/ml_signals.json (produced by optimizer),
then for each signal extracts a 60-day feature window from EOD2 CSVs.

Output: data/ml_dataset.npz containing:
  X      — (n_samples, 60, n_features) float32 array
  y      — (n_samples,) int array  [1=TARGET_HIT, 0=STOPPED_OUT]
  meta   — list of dicts with symbol, pattern, detected_on, return_pct

Features per day (20 total):
  Price (normalized as % change from prev close):
    open_pct, high_pct, low_pct, close_pct
  Volume:
    volume_raw (log-scaled), volume_ratio (vs 20-day avg)
  Delivery:
    delivery_pct (% of volume that was delivery, 0 if unavailable)
  Bar structure:
    body_pct      (close-open)/open
    upper_wick    (high-close)/close
    lower_wick    (open-low)/open
    bar_range     (high-low)/low
  EMA distances (% from price):
    dist_ema9, dist_ema21, dist_ema50, dist_ema200
  Momentum:
    rsi_14
  Fundamentals (static, repeated across all days):
    log_market_cap, pe_ratio_norm, roe_norm

Usage:
  python scripts/extract_features.py
  python scripts/extract_features.py --window 40  # use 40-day window instead of 60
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
logger = logging.getLogger("extract_features")

from app.ingest import EOD2_DAILY_DIR, _read_eod2_csv, _adjust_splits

WINDOW = 60       # days of history before signal
N_FEATURES = 20   # features per day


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
            if len(df) >= WINDOW + 10:
                data[symbol] = df
        except Exception:
            continue
    logger.info("Loaded %d stock CSVs", len(data))
    return data


def _load_delivery(symbol: str) -> dict[str, float]:
    """Load delivery % keyed by date string. Returns empty dict if unavailable."""
    from app.market_data import _get_delivery_dir
    dlv_dir = _get_delivery_dir()
    if not dlv_dir:
        return {}
    result = {}
    try:
        for fname in os.listdir(dlv_dir):
            if not fname.endswith('.csv'):
                continue
            path = os.path.join(dlv_dir, fname)
            df = pd.read_csv(path, dtype=str)
            df.columns = [c.strip().upper() for c in df.columns]
            if 'SYMBOL' not in df.columns or 'DELIV_PER' not in df.columns:
                continue
            rows = df[df['SYMBOL'].str.strip() == symbol]
            for _, row in rows.iterrows():
                try:
                    date_str = str(row.get('TRADE_DATE', row.get('DATE', ''))).strip()
                    pct = float(row['DELIV_PER'])
                    if date_str and not np.isnan(pct):
                        result[date_str] = pct
                except Exception:
                    continue
    except Exception:
        pass
    return result


def _load_fundamentals() -> dict[str, dict]:
    """Load fundamentals from local CDN cache or return empty."""
    cdn_path = os.path.join(ROOT, '..', 'public', 'api', 'fundamentals.json')
    if os.path.exists(cdn_path):
        with open(cdn_path) as f:
            rows = json.load(f)
        return {r['symbol']: r for r in rows}
    return {}


# ── EMA computation ───────────────────────────────────────────────────────────

def _ema(closes: np.ndarray, period: int) -> np.ndarray:
    out = np.full(len(closes), np.nan)
    if len(closes) < period:
        return out
    k = 2.0 / (period + 1)
    out[period - 1] = closes[:period].mean()
    for i in range(period, len(closes)):
        out[i] = closes[i] * k + out[i - 1] * (1 - k)
    return out


def _rsi(closes: np.ndarray, period: int = 14) -> np.ndarray:
    out = np.full(len(closes), np.nan)
    if len(closes) < period + 1:
        return out
    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = gains[:period].mean()
    avg_loss = losses[:period].mean()
    for i in range(period, len(closes)):
        avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        rs = avg_gain / avg_loss if avg_loss > 0 else 100
        out[i] = 100 - 100 / (1 + rs)
    return out


# ── Feature extraction ────────────────────────────────────────────────────────

def extract_window(df: pd.DataFrame, end_idx: int, delivery: dict,
                   fund: dict, window: int = WINDOW) -> np.ndarray | None:
    """Extract feature matrix for a single signal.
    
    Returns (window, N_FEATURES) float32 array or None if insufficient data.
    """
    start_idx = end_idx - window
    if start_idx < 1:
        return None

    sub = df.iloc[start_idx:end_idx]
    if len(sub) < window:
        return None

    closes = sub['close'].values.astype(float)
    opens  = sub['open'].values.astype(float)
    highs  = sub['high'].values.astype(float)
    lows   = sub['low'].values.astype(float)
    vols   = sub['volume'].values.astype(float)
    dates  = sub['date'].dt.strftime('%Y-%m-%d').values

    # Compute indicators on full window
    ema9   = _ema(closes, 9)
    ema21  = _ema(closes, 21)
    ema50  = _ema(closes, 50)
    ema200 = _ema(closes, 200) if end_idx >= 200 else np.full(window, np.nan)
    rsi14  = _rsi(closes, 14)

    # Volume ratio vs 20-day avg
    vol_avg = np.array([vols[max(0, i-20):i].mean() if i > 0 else vols[0] for i in range(window)])
    vol_ratio = np.where(vol_avg > 0, vols / vol_avg, 1.0)

    # Fundamentals (static — same for all days)
    mcap = fund.get('market_cap', 0) or 0
    pe   = fund.get('pe_ratio', 0) or 0
    roe  = fund.get('roe_latest', 0) or 0
    log_mcap  = np.log1p(mcap / 1e7) if mcap > 0 else 0.0  # log crores
    pe_norm   = min(pe / 100.0, 2.0) if pe > 0 else 0.0    # cap at 200 PE
    roe_norm  = min(roe / 50.0, 1.0) if roe > 0 else 0.0   # cap at 50% ROE

    features = np.zeros((window, N_FEATURES), dtype=np.float32)

    prev_close = closes[0]
    for i in range(window):
        c = closes[i]
        o = opens[i]
        h = highs[i]
        l = lows[i]
        v = vols[i]
        pc = prev_close if prev_close > 0 else c

        # Price % changes (normalized — removes absolute price scale)
        features[i, 0] = (o - pc) / pc        # open_pct
        features[i, 1] = (h - pc) / pc        # high_pct
        features[i, 2] = (l - pc) / pc        # low_pct
        features[i, 3] = (c - pc) / pc        # close_pct

        # Volume
        features[i, 4] = np.log1p(v) / 20.0  # log volume (normalized)
        features[i, 5] = min(vol_ratio[i], 5.0) / 5.0  # volume ratio (capped at 5x)

        # Delivery %
        dlv = delivery.get(dates[i], 0.0)
        features[i, 6] = dlv / 100.0          # delivery_pct (0-1)

        # Bar structure
        features[i, 7]  = (c - o) / o if o > 0 else 0   # body_pct
        features[i, 8]  = (h - c) / c if c > 0 else 0   # upper_wick
        features[i, 9]  = (o - l) / o if o > 0 else 0   # lower_wick
        features[i, 10] = (h - l) / l if l > 0 else 0   # bar_range

        # EMA distances (% from price)
        features[i, 11] = (c - ema9[i])   / c if not np.isnan(ema9[i])   and c > 0 else 0
        features[i, 12] = (c - ema21[i])  / c if not np.isnan(ema21[i])  and c > 0 else 0
        features[i, 13] = (c - ema50[i])  / c if not np.isnan(ema50[i])  and c > 0 else 0
        features[i, 14] = (c - ema200[i]) / c if not np.isnan(ema200[i]) and c > 0 else 0

        # RSI (normalized 0-1)
        features[i, 15] = rsi14[i] / 100.0 if not np.isnan(rsi14[i]) else 0.5

        # Fundamentals (static)
        features[i, 16] = log_mcap
        features[i, 17] = pe_norm
        features[i, 18] = roe_norm

        # Unused slot (reserved for market breadth — add later)
        features[i, 19] = 0.0

        prev_close = c

    # Clip extreme values (outliers from data errors)
    features = np.clip(features, -5.0, 5.0)
    return features


# ── Main ──────────────────────────────────────────────────────────────────────

def main(window: int = WINDOW):
    signals_path = os.path.join(ROOT, 'data', 'ml_signals.json')
    if not os.path.exists(signals_path):
        logger.error("No signals file found at %s — run optimizer first", signals_path)
        sys.exit(1)

    with open(signals_path) as f:
        signals = json.load(f)
    logger.info("Loaded %d labeled signals", len(signals))

    all_data = _load_csvs()
    fundamentals = _load_fundamentals()

    X_list, y_list, meta_list = [], [], []
    skipped = 0

    by_symbol = {}
    for sig in signals:
        by_symbol.setdefault(sig['symbol'], []).append(sig)

    for sym, sigs in by_symbol.items():
        df = all_data.get(sym)
        if df is None:
            skipped += len(sigs)
            continue

        delivery = _load_delivery(sym)
        fund = fundamentals.get(sym, {})
        dates = df['date'].dt.date.values

        for sig in sigs:
            detected = date.fromisoformat(sig['detected_on'])
            # Find index of detection date in df
            end_idx = np.searchsorted(dates, detected, side='right')
            if end_idx < window + 1:
                skipped += 1
                continue

            feat = extract_window(df, end_idx, delivery, fund, window)
            if feat is None:
                skipped += 1
                continue

            X_list.append(feat)
            y_list.append(sig['label'])
            meta_list.append({
                'symbol':      sig['symbol'],
                'pattern':     sig['pattern'],
                'detected_on': sig['detected_on'],
                'return_pct':  sig['return_pct'],
                'outcome':     sig['outcome'],
            })

    if not X_list:
        logger.error("No samples extracted — check signals file and EOD2 data")
        sys.exit(1)

    X = np.array(X_list, dtype=np.float32)
    y = np.array(y_list, dtype=np.int32)

    out_path = os.path.join(ROOT, 'data', 'ml_dataset.npz')
    np.savez_compressed(out_path, X=X, y=y)

    # Save meta separately (numpy can't store dicts)
    meta_path = os.path.join(ROOT, 'data', 'ml_meta.json')
    with open(meta_path, 'w') as f:
        json.dump(meta_list, f)

    win_rate = y.mean() * 100
    logger.info("Dataset: %d samples | %d features/day | %d-day window | %.1f%% win rate",
                len(X), N_FEATURES, window, win_rate)
    logger.info("Skipped: %d signals (insufficient history)", skipped)
    logger.info("Saved → %s", out_path)
    print(f"\n✅ Dataset ready: {len(X)} samples × {window} days × {N_FEATURES} features")
    print(f"   Win rate: {win_rate:.1f}% | Saved to {out_path}")
    print(f"\nNext step: upload ml_dataset.npz to Google Colab and run notebooks/train_model.ipynb")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--window", type=int, default=WINDOW, help="Days of history per sample")
    args = parser.parse_args()
    main(args.window)
