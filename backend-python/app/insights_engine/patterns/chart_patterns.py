"""Chart pattern detectors that output drawing coordinates.

Each function takes a DataFrame with columns: ts, open, high, low, close, volume
and returns a list of detected patterns with drawing_points for the frontend.
"""
import pandas as pd
import numpy as np
from typing import List, Dict, Optional
from datetime import date


def _pivots(df: pd.DataFrame, window: int = 5) -> tuple:
    """Find pivot highs and lows."""
    highs, lows = [], []
    for i in range(window, len(df) - window):
        if df['high'].iloc[i] == df['high'].iloc[i - window:i + window + 1].max():
            highs.append(i)
        if df['low'].iloc[i] == df['low'].iloc[i - window:i + window + 1].min():
            lows.append(i)
    return highs, lows


def _to_date(ts) -> str:
    if isinstance(ts, str): return ts[:10]
    if isinstance(ts, date): return ts.isoformat()
    return pd.Timestamp(ts).strftime('%Y-%m-%d')


def detect_double_top(df: pd.DataFrame) -> Optional[Dict]:
    """Detect double top (bearish) pattern."""
    if len(df) < 40: return None
    highs, lows = _pivots(df, 5)
    if len(highs) < 2 or len(lows) < 1: return None

    for i in range(len(highs) - 1):
        h1_idx, h2_idx = highs[i], highs[i + 1]
        if h2_idx - h1_idx < 10: continue  # too close

        h1, h2 = df['high'].iloc[h1_idx], df['high'].iloc[h2_idx]
        # Tops should be within 2% of each other
        if abs(h1 - h2) / max(h1, h2) > 0.02: continue

        # Find neckline (lowest low between the two tops)
        between = df['low'].iloc[h1_idx:h2_idx + 1]
        neck_idx = between.idxmin()
        neckline = df['low'].iloc[neck_idx]

        # Current price should be near or below neckline
        current = df['close'].iloc[-1]
        if current > h2 * 0.98: continue  # still above tops

        target = neckline - (max(h1, h2) - neckline)
        return {
            'pattern': 'Double Top',
            'signal_type': 'SELL',
            'buy_price': current,
            'stop_loss': round(max(h1, h2) * 1.01, 2),
            'target_price': round(max(target, current * 0.9), 2),
            'risk_reward': round(abs(current - target) / abs(max(h1, h2) * 1.01 - current), 1) if abs(max(h1, h2) * 1.01 - current) > 0 else 0,
            'extra': {
                'drawing_points': [
                    {'date': _to_date(df['ts'].iloc[h1_idx]), 'price': round(h1, 2)},
                    {'date': _to_date(df['ts'].iloc[neck_idx]), 'price': round(neckline, 2)},
                    {'date': _to_date(df['ts'].iloc[h2_idx]), 'price': round(h2, 2)},
                ],
                'neckline': round(neckline, 2),
            }
        }
    return None


def detect_double_bottom(df: pd.DataFrame) -> Optional[Dict]:
    """Detect double bottom (bullish) pattern."""
    if len(df) < 40: return None
    highs, lows = _pivots(df, 5)
    if len(lows) < 2 or len(highs) < 1: return None

    for i in range(len(lows) - 1):
        l1_idx, l2_idx = lows[i], lows[i + 1]
        if l2_idx - l1_idx < 10: continue

        l1, l2 = df['low'].iloc[l1_idx], df['low'].iloc[l2_idx]
        if abs(l1 - l2) / min(l1, l2) > 0.02: continue

        between = df['high'].iloc[l1_idx:l2_idx + 1]
        neck_idx = between.idxmax()
        neckline = df['high'].iloc[neck_idx]

        current = df['close'].iloc[-1]
        if current < min(l1, l2) * 1.02: continue

        target = neckline + (neckline - min(l1, l2))
        return {
            'pattern': 'Double Bottom',
            'signal_type': 'BUY',
            'buy_price': round(current, 2),
            'stop_loss': round(min(l1, l2) * 0.99, 2),
            'target_price': round(target, 2),
            'risk_reward': round(abs(target - current) / abs(current - min(l1, l2) * 0.99), 1) if abs(current - min(l1, l2) * 0.99) > 0 else 0,
            'extra': {
                'drawing_points': [
                    {'date': _to_date(df['ts'].iloc[l1_idx]), 'price': round(l1, 2)},
                    {'date': _to_date(df['ts'].iloc[neck_idx]), 'price': round(neckline, 2)},
                    {'date': _to_date(df['ts'].iloc[l2_idx]), 'price': round(l2, 2)},
                ],
                'neckline': round(neckline, 2),
            }
        }
    return None


def detect_triangle(df: pd.DataFrame) -> Optional[Dict]:
    """Detect ascending/descending/symmetrical triangle."""
    if len(df) < 30: return None
    highs, lows = _pivots(df, 4)
    if len(highs) < 2 or len(lows) < 2: return None

    # Use last few pivots
    recent_highs = highs[-3:] if len(highs) >= 3 else highs[-2:]
    recent_lows = lows[-3:] if len(lows) >= 3 else lows[-2:]

    h_prices = [df['high'].iloc[i] for i in recent_highs]
    l_prices = [df['low'].iloc[i] for i in recent_lows]

    # Trend of highs and lows
    h_slope = (h_prices[-1] - h_prices[0]) / max(len(h_prices), 1)
    l_slope = (l_prices[-1] - l_prices[0]) / max(len(l_prices), 1)

    pattern_name = None
    signal = None

    if abs(h_slope) < h_prices[0] * 0.001 and l_slope > 0:
        pattern_name = 'Ascending Triangle'
        signal = 'BUY'
    elif h_slope < 0 and abs(l_slope) < l_prices[0] * 0.001:
        pattern_name = 'Descending Triangle'
        signal = 'SELL'
    elif h_slope < 0 and l_slope > 0:
        pattern_name = 'Symmetrical Triangle'
        signal = 'BUY' if df['close'].iloc[-1] > df['close'].iloc[-5] else 'SELL'
    else:
        return None

    current = df['close'].iloc[-1]
    resistance = max(h_prices)
    support = min(l_prices)
    height = resistance - support

    points = []
    for i in recent_highs:
        points.append({'date': _to_date(df['ts'].iloc[i]), 'price': round(df['high'].iloc[i], 2)})
    for i in recent_lows:
        points.append({'date': _to_date(df['ts'].iloc[i]), 'price': round(df['low'].iloc[i], 2)})
    points.sort(key=lambda p: p['date'])

    return {
        'pattern': pattern_name,
        'signal_type': signal,
        'buy_price': round(current, 2),
        'stop_loss': round(support * 0.99, 2) if signal == 'BUY' else round(resistance * 1.01, 2),
        'target_price': round(resistance + height, 2) if signal == 'BUY' else round(support - height, 2),
        'risk_reward': round(height / abs(current - support), 1) if signal == 'BUY' and abs(current - support) > 0 else 1.0,
        'extra': {
            'drawing_points': points,
            'resistance': round(resistance, 2),
            'support': round(support, 2),
        }
    }


def detect_cup_and_handle(df: pd.DataFrame) -> Optional[Dict]:
    """Detect cup and handle (bullish) pattern."""
    if len(df) < 30: return None

    # Look at last 60 candles for cup formation
    window = min(60, len(df))
    segment = df.iloc[-window:].reset_index(drop=True)

    for cup_len in range(25, window - 5):
        cup = segment.iloc[:cup_len]
        left_rim = cup['close'].iloc[:5].max()
        right_rim = cup['close'].iloc[-5:].max()
        cup_low = cup['low'].min()
        cup_low_idx = cup['low'].idxmin()

        depth = max(left_rim, right_rim) - cup_low
        if depth < left_rim * 0.05: continue  # at least 5% depth
        if abs(left_rim - right_rim) > left_rim * 0.03: continue  # rims within 3%

        # Handle
        handle = segment.iloc[cup_len:]
        if len(handle) < 3: continue
        handle_high = handle['high'].max()
        handle_low = handle['low'].min()
        handle_depth = handle_high - handle_low

        if handle_depth > depth * 0.4: continue  # handle < 40% of cup

        current = segment['close'].iloc[-1]
        breakout_level = max(left_rim, right_rim)
        target = breakout_level + depth

        return {
            'pattern': 'Cup & Handle',
            'signal_type': 'BUY',
            'buy_price': round(current, 2),
            'stop_loss': round(handle_low * 0.99, 2),
            'target_price': round(target, 2),
            'risk_reward': round(abs(target - current) / abs(current - handle_low * 0.99), 1) if abs(current - handle_low * 0.99) > 0 else 0,
            'extra': {
                'drawing_points': [
                    {'date': _to_date(segment['ts'].iloc[0]), 'price': round(left_rim, 2)},
                    {'date': _to_date(segment['ts'].iloc[cup_low_idx]), 'price': round(cup_low, 2)},
                    {'date': _to_date(segment['ts'].iloc[cup_len - 1]), 'price': round(right_rim, 2)},
                    {'date': _to_date(handle['ts'].iloc[handle['low'].idxmin() - cup_len] if (handle['low'].idxmin() - cup_len) >= 0 else handle['ts'].iloc[0]), 'price': round(handle_low, 2)},
                    {'date': _to_date(segment['ts'].iloc[-1]), 'price': round(current, 2)},
                ],
                'breakout_level': round(breakout_level, 2),
                'cup_depth': round(depth, 2),
            }
        }
    return None


# All detectors
ALL_DETECTORS = [
    detect_double_top,
    detect_double_bottom,
    detect_triangle,
    detect_cup_and_handle,
]


def scan_patterns(df: pd.DataFrame, symbol: str) -> List[Dict]:
    """Run all pattern detectors on a symbol's data. Returns list of detected patterns."""
    results = []
    for detector in ALL_DETECTORS:
        try:
            result = detector(df)
            if result:
                result['symbol'] = symbol
                result['detected_on'] = _to_date(df['ts'].iloc[-1])
                results.append(result)
        except Exception:
            continue
    return results
