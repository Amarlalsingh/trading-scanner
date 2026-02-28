#!/usr/bin/env python3
"""Feature extraction for ML model training.

Reads labeled signals from data/ml_signals.json (produced by optimizer),
then for each signal extracts a 60-day feature window from EOD2 CSVs.

Output: data/ml_dataset.npz containing:
  X      — (n_samples, 60, n_features) float32 array
  y      — (n_samples,) int array  [1=TARGET_HIT, 0=STOPPED_OUT]
  meta   — list of dicts with symbol, pattern, detected_on, return_pct

Features per day (28 total):

  Price (normalized as % change from prev close):
    open_pct, high_pct, low_pct, close_pct

  Volume:
    log_volume        — log-scaled raw volume (absolute size matters)
    volume_ratio      — vs 20-day avg (relative spike)
    volume_trend_5d   — slope of volume over last 5 days (rising/falling)

  Delivery:
    delivery_pct      — % of traded volume that was delivery (0 if unavailable)

  Bar structure:
    body_pct          — (close-open)/open
    upper_wick        — (high-close)/close
    lower_wick        — (open-low)/open
    bar_range         — (high-low)/low

  EMA distances (% from price):
    dist_ema9, dist_ema21, dist_ema50, dist_ema200

  Momentum (RSI-based — key finding from RogueQuant research):
    rsi_14            — current RSI level
    rsi_slope_5d      — RSI direction over last 5 days (COUNTERINTUITIVE: declining RSI at breakout = better)
    rsi_5d_ago        — RSI level 5 days before (was it oversold before breakout?)

  MACD:
    macd_line         — MACD line (12-26 EMA diff, normalized)
    macd_signal       — signal line (9-day EMA of MACD)
    macd_hist         — histogram (momentum acceleration)

  Bollinger Band position:
    bb_position       — where price sits in BB (0=lower band, 1=upper band)
    bb_width          — band width (volatility compression indicator)

  Fundamentals (static, repeated across all days):
    log_market_cap, pe_ratio_norm, roe_norm, sales_growth_norm

Usage:
  python scripts/extract_features.py
  python scripts/extract_features.py --window 40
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

WINDOW = 60
N_FEATURES = 28  # updated from 20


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


def _macd(closes: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Returns (macd_line, signal_line, histogram)."""
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    macd_line = ema12 - ema26
    signal = _ema(np.where(np.isnan(macd_line), 0, macd_line), 9)
    hist = macd_line - signal
    return macd_line, signal, hist


def _bollinger(closes: np.ndarray, period: int = 20) -> tuple[np.ndarray, np.ndarray]:
    """Returns (bb_position 0-1, bb_width as % of middle band)."""
    n = len(closes)
    bb_pos = np.full(n, np.nan)
    bb_wid = np.full(n, np.nan)
    for i in range(period - 1, n):
        window = closes[i - period + 1:i + 1]
        mid = window.mean()
        std = window.std()
        upper = mid + 2 * std
        lower = mid - 2 * std
        band_range = upper - lower
        if band_range > 0:
            bb_pos[i] = (closes[i] - lower) / band_range
            bb_wid[i] = band_range / mid if mid > 0 else 0
    return bb_pos, bb_wid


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

    # Compute all indicators on the window
    ema9   = _ema(closes, 9)
    ema21  = _ema(closes, 21)
    ema50  = _ema(closes, 50)
    ema200 = _ema(closes, 200) if end_idx >= 200 else np.full(window, np.nan)
    rsi14  = _rsi(closes, 14)
    macd_line, macd_sig, macd_hist = _macd(closes)
    bb_pos, bb_wid = _bollinger(closes)

    # Volume ratio vs 20-day avg
    vol_avg = np.array([vols[max(0, i-20):i].mean() if i > 0 else vols[0] for i in range(window)])
    vol_ratio = np.where(vol_avg > 0, vols / vol_avg, 1.0)

    # Normalize MACD by price level
    macd_norm = np.where(closes > 0, macd_line / closes, 0)
    macd_sig_norm = np.where(closes > 0, macd_sig / closes, 0)
    macd_hist_norm = np.where(closes > 0, macd_hist / closes, 0)

    # Fundamentals (static)
    mcap = fund.get('market_cap', 0) or 0
    pe   = fund.get('pe_ratio', 0) or 0
    roe  = fund.get('roe_latest', 0) or 0
    sg   = fund.get('sales_growth_ttm', 0) or 0
    log_mcap   = np.log1p(mcap / 1e7) if mcap > 0 else 0.0
    pe_norm    = min(pe / 100.0, 2.0) if pe > 0 else 0.0
    roe_norm   = min(roe / 50.0, 1.0) if roe > 0 else 0.0
    sg_norm    = np.clip(sg / 50.0, -1.0, 2.0) if sg else 0.0

    features = np.zeros((window, N_FEATURES), dtype=np.float32)
    prev_close = closes[0]

    for i in range(window):
        c = closes[i]
        o = opens[i]
        h = highs[i]
        l = lows[i]
        v = vols[i]
        pc = prev_close if prev_close > 0 else c

        # ── Price % changes ──────────────────────────────────────────────────
        features[i, 0] = (o - pc) / pc        # open_pct
        features[i, 1] = (h - pc) / pc        # high_pct
        features[i, 2] = (l - pc) / pc        # low_pct
        features[i, 3] = (c - pc) / pc        # close_pct

        # ── Volume ───────────────────────────────────────────────────────────
        features[i, 4] = np.log1p(v) / 20.0                    # log_volume
        features[i, 5] = min(vol_ratio[i], 5.0) / 5.0          # volume_ratio
        # Volume trend: slope over last 5 days (positive = rising volume)
        if i >= 5:
            v5 = vols[i-4:i+1]
            v_avg5 = v5.mean()
            features[i, 6] = (v5[-1] - v5[0]) / v_avg5 if v_avg5 > 0 else 0
        else:
            features[i, 6] = 0.0                                # volume_trend_5d

        # ── Delivery ─────────────────────────────────────────────────────────
        features[i, 7] = (delivery.get(dates[i], 0.0)) / 100.0 # delivery_pct

        # ── Bar structure ────────────────────────────────────────────────────
        features[i, 8]  = (c - o) / o if o > 0 else 0          # body_pct
        features[i, 9]  = (h - c) / c if c > 0 else 0          # upper_wick
        features[i, 10] = (o - l) / o if o > 0 else 0          # lower_wick
        features[i, 11] = (h - l) / l if l > 0 else 0          # bar_range

        # ── EMA distances ────────────────────────────────────────────────────
        features[i, 12] = (c - ema9[i])   / c if not np.isnan(ema9[i])   and c > 0 else 0
        features[i, 13] = (c - ema21[i])  / c if not np.isnan(ema21[i])  and c > 0 else 0
        features[i, 14] = (c - ema50[i])  / c if not np.isnan(ema50[i])  and c > 0 else 0
        features[i, 15] = (c - ema200[i]) / c if not np.isnan(ema200[i]) and c > 0 else 0

        # ── RSI (key finding: slope matters more than level) ─────────────────
        features[i, 16] = rsi14[i] / 100.0 if not np.isnan(rsi14[i]) else 0.5  # rsi_14
        # RSI slope over last 5 days — COUNTERINTUITIVE: declining RSI at breakout = better signal
        if i >= 5 and not np.isnan(rsi14[i]) and not np.isnan(rsi14[i-5]):
            features[i, 17] = (rsi14[i] - rsi14[i-5]) / 100.0  # rsi_slope_5d
        else:
            features[i, 17] = 0.0
        # RSI 5 days ago (was it oversold before breakout?)
        if i >= 5 and not np.isnan(rsi14[i-5]):
            features[i, 18] = rsi14[i-5] / 100.0               # rsi_5d_ago
        else:
            features[i, 18] = 0.5

        # ── MACD ─────────────────────────────────────────────────────────────
        features[i, 19] = np.clip(macd_norm[i], -0.1, 0.1) / 0.1 if not np.isnan(macd_norm[i]) else 0
        features[i, 20] = np.clip(macd_sig_norm[i], -0.1, 0.1) / 0.1 if not np.isnan(macd_sig_norm[i]) else 0
        features[i, 21] = np.clip(macd_hist_norm[i], -0.05, 0.05) / 0.05 if not np.isnan(macd_hist_norm[i]) else 0

        # ── Bollinger Bands ───────────────────────────────────────────────────
        features[i, 22] = np.clip(bb_pos[i], 0, 1) if not np.isnan(bb_pos[i]) else 0.5  # bb_position
        features[i, 23] = np.clip(bb_wid[i], 0, 0.2) / 0.2 if not np.isnan(bb_wid[i]) else 0  # bb_width

        # ── Fundamentals (static) ─────────────────────────────────────────────
        features[i, 24] = log_mcap
        features[i, 25] = pe_norm
        features[i, 26] = roe_norm
        features[i, 27] = sg_norm

        prev_close = c

    # Clip extreme values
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

    total = len(X_list)
    logger.info("Extracted %d samples — saving in chunks to avoid OOM", total)

    # Save in 200K-sample chunks to avoid OOM (each chunk ~1.3GB uncompressed → ~200MB compressed)
    CHUNK = 200_000
    chunk_dir = os.path.join(ROOT, 'data', 'ml_chunks')
    os.makedirs(chunk_dir, exist_ok=True)

    for ci, start in enumerate(range(0, total, CHUNK)):
        end = min(start + CHUNK, total)
        X_chunk = np.array(X_list[start:end], dtype=np.float32)
        y_chunk = np.array(y_list[start:end], dtype=np.int32)
        chunk_path = os.path.join(chunk_dir, f'chunk_{ci:04d}.npz')
        np.savez_compressed(chunk_path, X=X_chunk, y=y_chunk)
        logger.info("Chunk %d: %d samples → %s (%.0fMB)", ci, len(X_chunk), chunk_path,
                    os.path.getsize(chunk_path) / 1e6)
        del X_chunk, y_chunk  # free memory immediately

    n_chunks = len(range(0, total, CHUNK))
    win_rate = sum(y_list) / total * 100

    # Save meta
    meta_path = os.path.join(ROOT, 'data', 'ml_meta.json')
    with open(meta_path, 'w') as f:
        json.dump(meta_list, f)

    logger.info("Done: %d samples in %d chunks | %.1f%% win rate", total, n_chunks, win_rate)
    print(f"\n✅ Dataset: {total:,} samples | {win_rate:.1f}% win rate | {n_chunks} chunk files")
    print(f"   Chunks saved to {chunk_dir}/")
    print(f"   Meta saved to {meta_path}")
    print(f"\nNext: upload all chunk files + ml_meta.json to Google Colab")
    print(f"      Run notebooks/train_model.ipynb (it handles merging chunks)")
    return  # skip the old single-file save below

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
