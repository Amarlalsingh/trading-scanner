"""ML signal scorer — loads trained LightGBM model and scores signals.

The model was trained on 2.47M labeled stock-days (5 years, 3000 NSE stocks).
It predicts probability that a stock-day will hit +8% before -3% in 30 days.

Usage:
    from app.ml_scorer import score_signal
    prob = score_signal(df, end_idx, delivery, fund)
    if prob >= THRESHOLD:
        # show signal
"""
import os
import logging
import pickle
import warnings
import numpy as np
import pandas as pd
from typing import Optional

logger = logging.getLogger(__name__)

# Suppress noisy sklearn warnings (version mismatch + feature names)
warnings.filterwarnings('ignore', category=UserWarning, module='sklearn')
warnings.filterwarnings('ignore', category=FutureWarning, module='sklearn')
try:
    from sklearn.exceptions import InconsistentVersionWarning
    warnings.filterwarnings('ignore', category=InconsistentVersionWarning)
except ImportError:
    pass

MODEL_PATH = os.path.join(os.path.dirname(__file__), '..', 'models', 'signal_scorer.pkl')
THRESHOLD = 0.80      # stored in DB + shown in scan page (~56-60% realistic win rate)
PA_THRESHOLD = 0.80  # Price Action signals — same as pattern threshold

_model_cache = None


def _load_model():
    global _model_cache
    if _model_cache is not None:
        return _model_cache
    if not os.path.exists(MODEL_PATH):
        logger.debug("ML model not found at %s — scoring disabled", MODEL_PATH)
        return None
    try:
        with open(MODEL_PATH, 'rb') as f:
            data = pickle.load(f)
        _model_cache = data
        logger.info("ML model loaded | AUC: %.3f | threshold: %.2f | filtered win rate: %.1f%%",
                    data.get('auc', 0), data.get('threshold', THRESHOLD),
                    data.get('filtered_win_rate', 0) * 100)
        return data
    except Exception as e:
        logger.warning("Failed to load ML model: %s", e)
        return None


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


def _macd(closes: np.ndarray):
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    line = ema12 - ema26
    signal = _ema(np.where(np.isnan(line), 0, line), 9)
    return line, signal, line - signal


def _bollinger(closes: np.ndarray, period: int = 20):
    n = len(closes)
    pos = np.full(n, np.nan)
    wid = np.full(n, np.nan)
    for i in range(period - 1, n):
        w = closes[i - period + 1:i + 1]
        mid, std = w.mean(), w.std()
        rng = 4 * std
        if rng > 0:
            pos[i] = (closes[i] - (mid - 2 * std)) / rng
            wid[i] = rng / mid if mid > 0 else 0
    return pos, wid


def extract_features(df: pd.DataFrame, fund: dict = None, delivery: dict = None,
                     window: int = 60) -> Optional[np.ndarray]:
    """Extract 60-day feature window from a DataFrame ending at the last row.
    
    Returns (window, 28) float32 array or None if insufficient data.
    """
    if len(df) < window + 1:
        return None

    sub = df.iloc[-window:]
    closes = sub['close'].values.astype(float)
    opens  = sub['open'].values.astype(float)
    highs  = sub['high'].values.astype(float)
    lows   = sub['low'].values.astype(float)
    vols   = sub['volume'].values.astype(float)

    # Pre-compute indicators
    ema9,  ema21  = _ema(closes, 9),  _ema(closes, 21)
    ema50, ema200 = _ema(closes, 50), _ema(closes, 200) if len(df) >= 200 else np.full(window, np.nan)
    rsi14 = _rsi(closes, 14)
    macd_line, macd_sig, macd_hist = _macd(closes)
    bb_pos, bb_wid = _bollinger(closes)

    vol_avg = np.array([vols[max(0, i-20):i].mean() if i > 0 else vols[0] for i in range(window)])
    vol_ratio = np.where(vol_avg > 0, vols / vol_avg, 1.0)

    # Fundamentals
    fund = fund or {}
    mcap = fund.get('market_cap', 0) or 0
    pe   = fund.get('pe_ratio', 0) or 0
    roe  = fund.get('roe_latest', 0) or 0
    sg   = fund.get('sales_growth_ttm', 0) or 0
    log_mcap = np.log1p(mcap / 1e7) if mcap > 0 else 0.0
    pe_norm  = min(pe / 100.0, 2.0) if pe > 0 else 0.0
    roe_norm = min(roe / 50.0, 1.0) if roe > 0 else 0.0
    sg_norm  = np.clip(sg / 50.0, -1.0, 2.0) if sg else 0.0

    delivery = delivery or {}
    features = np.zeros((window, 28), dtype=np.float32)
    prev = closes[0]

    for i in range(window):
        c, o, h, l, v = closes[i], opens[i], highs[i], lows[i], vols[i]
        pc = prev if prev > 0 else c

        features[i, 0]  = (o - pc) / pc
        features[i, 1]  = (h - pc) / pc
        features[i, 2]  = (l - pc) / pc
        features[i, 3]  = (c - pc) / pc
        features[i, 4]  = np.log1p(v) / 20.0
        features[i, 5]  = min(vol_ratio[i], 5.0) / 5.0
        features[i, 6]  = (vols[i] - vols[i-4]) / vols[i-4:i].mean() if i >= 5 and vols[i-4:i].mean() > 0 else 0
        features[i, 7]  = 0.0  # delivery (not available in real-time)
        features[i, 8]  = (c - o) / o if o > 0 else 0
        features[i, 9]  = (h - c) / c if c > 0 else 0
        features[i, 10] = (o - l) / o if o > 0 else 0
        features[i, 11] = (h - l) / l if l > 0 else 0
        features[i, 12] = (c - ema9[i])   / c if not np.isnan(ema9[i])   and c > 0 else 0
        features[i, 13] = (c - ema21[i])  / c if not np.isnan(ema21[i])  and c > 0 else 0
        features[i, 14] = (c - ema50[i])  / c if not np.isnan(ema50[i])  and c > 0 else 0
        features[i, 15] = (c - ema200[i]) / c if not np.isnan(ema200[i]) and c > 0 else 0
        features[i, 16] = rsi14[i] / 100.0 if not np.isnan(rsi14[i]) else 0.5
        features[i, 17] = (rsi14[i] - rsi14[i-5]) / 100.0 if i >= 5 and not np.isnan(rsi14[i]) and not np.isnan(rsi14[i-5]) else 0
        features[i, 18] = rsi14[i-5] / 100.0 if i >= 5 and not np.isnan(rsi14[i-5]) else 0.5
        features[i, 19] = np.clip(macd_line[i] / c, -0.1, 0.1) / 0.1 if not np.isnan(macd_line[i]) and c > 0 else 0
        features[i, 20] = np.clip(macd_sig[i]  / c, -0.1, 0.1) / 0.1 if not np.isnan(macd_sig[i])  and c > 0 else 0
        features[i, 21] = np.clip(macd_hist[i] / c, -0.05, 0.05) / 0.05 if not np.isnan(macd_hist[i]) and c > 0 else 0
        features[i, 22] = np.clip(bb_pos[i], 0, 1) if not np.isnan(bb_pos[i]) else 0.5
        features[i, 23] = np.clip(bb_wid[i], 0, 0.2) / 0.2 if not np.isnan(bb_wid[i]) else 0
        features[i, 24] = log_mcap
        features[i, 25] = pe_norm
        features[i, 26] = roe_norm
        features[i, 27] = sg_norm
        prev = c

    return np.clip(features, -5.0, 5.0)


def score_signal(df: pd.DataFrame, fund: dict = None, delivery: dict = None) -> Optional[float]:
    """Score a signal. Returns probability (0-1) or None if model not available.
    
    Args:
        df: OHLCV DataFrame with at least 61 rows, sorted oldest→newest
        fund: fundamentals dict (market_cap, pe_ratio, roe_latest, sales_growth_ttm)
        delivery: delivery % dict keyed by date string (optional)
    
    Returns:
        float probability 0-1, or None if model unavailable
    """
    model_data = _load_model()
    if model_data is None:
        return None

    features = extract_features(df, fund, delivery)
    if features is None:
        return None

    try:
        model = model_data['model']
        X = features.reshape(1, -1)
        prob = float(model.predict_proba(X)[0][1])
        return prob
    except Exception as e:
        logger.debug("ML scoring failed: %s", e)
        return None


def should_show_signal(df: pd.DataFrame, fund: dict = None,
                       delivery: dict = None, threshold: float = THRESHOLD) -> bool:
    """Returns True if signal passes ML quality filter."""
    model_data = _load_model()
    if model_data is None:
        return True  # no model = show all signals (fallback to rule-based only)

    prob = score_signal(df, fund, delivery)
    if prob is None:
        return True  # scoring failed = show signal

    t = model_data.get('threshold', threshold)
    return prob >= t
