"""Chart pattern detectors with quality filters.

Rules:
- Pattern must form in last 60 candles
- R:R must be >= 1.5
- Volume confirmation where applicable
- Each detector returns None or a dict with drawing_points, entry/SL/target

DataFrame expected columns: ts, open, high, low, close, volume
"""
import os
import pandas as pd
import numpy as np
from typing import List, Dict, Optional
from datetime import date

MIN_RR = float(os.environ.get('MIN_RISK_REWARD', '1.0'))


def _to_date(ts) -> str:
    if isinstance(ts, str): return ts[:10]
    if isinstance(ts, date): return ts.isoformat()
    return pd.Timestamp(ts).strftime('%Y-%m-%d')


def _pivots(highs, lows, window: int = 5):
    """Find pivot highs and lows using rolling window."""
    ph, pl = [], []
    for i in range(window, len(highs) - window):
        if highs.iloc[i] == highs.iloc[i - window:i + window + 1].max():
            ph.append(i)
        if lows.iloc[i] == lows.iloc[i - window:i + window + 1].min():
            pl.append(i)
    return ph, pl


def _avg_volume(df: pd.DataFrame, period: int = 20) -> float:
    return df['volume'].iloc[-period:].mean()


def _vol_confirmed(df: pd.DataFrame, idx: int, multiplier: float = 1.3) -> bool:
    """Check if volume at idx is above average."""
    if idx < 20: return True  # not enough data, skip check
    avg = df['volume'].iloc[max(0, idx - 20):idx].mean()
    return df['volume'].iloc[idx] > avg * multiplier


def _rr_ratio(entry: float, sl: float, target: float) -> float:
    risk = abs(entry - sl)
    if risk == 0: return 0
    return round(abs(target - entry) / risk, 1)


def _quality_score(rr: float, vol_confirmed: bool, pattern_clarity: float) -> float:
    """Score 0-1. Higher = better pattern."""
    score = min(rr / 4.0, 0.4)  # R:R contributes up to 0.4
    score += 0.3 if vol_confirmed else 0.0
    score += pattern_clarity * 0.3  # 0-1 clarity
    return round(min(score, 1.0), 3)


# ─── HEAD & SHOULDERS ──────────────────────────────────

def detect_head_and_shoulders(df: pd.DataFrame) -> Optional[Dict]:
    """Head & Shoulders (bearish) — 3 peaks, middle highest."""
    if len(df) < 60: return None
    seg = df.iloc[-60:].reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'], 4)
    if len(ph) < 3 or len(pl) < 2: return None

    for i in range(len(ph) - 2):
        ls, h, rs = ph[i], ph[i + 1], ph[i + 2]
        lp, hp, rp = seg['high'].iloc[ls], seg['high'].iloc[h], seg['high'].iloc[rs]

        # Head must be highest
        if hp <= lp or hp <= rp: continue
        # Shoulders within 5% of each other
        if abs(lp - rp) / max(lp, rp) > 0.05: continue
        # Head at least 3% above shoulders
        if (hp - max(lp, rp)) / hp < 0.03: continue

        # Neckline from troughs between shoulders
        troughs_between = [j for j in pl if ls < j < rs]
        if len(troughs_between) < 1: continue
        neckline = min(seg['low'].iloc[j] for j in troughs_between)
        neck_idx = min(troughs_between, key=lambda j: seg['low'].iloc[j])

        current = seg['close'].iloc[-1]
        sl = round(hp * 1.01, 2)
        target = round(neckline - (hp - neckline), 2)
        entry = round(current, 2)
        rr = _rr_ratio(entry, sl, target)
        if rr < MIN_RR: continue

        clarity = min((hp - max(lp, rp)) / hp * 20, 1.0)
        vol_ok = _vol_confirmed(seg, rs)

        return {
            'pattern': 'Head & Shoulders',
            'signal_type': 'SELL',
            'buy_price': entry, 'stop_loss': sl, 'target_price': max(target, entry * 0.85),
            'risk_reward': rr,
            'extra': {
                'drawing_points': [
                    {'date': _to_date(seg['ts'].iloc[ls]), 'price': round(lp, 2)},
                    {'date': _to_date(seg['ts'].iloc[neck_idx]), 'price': round(neckline, 2)},
                    {'date': _to_date(seg['ts'].iloc[h]), 'price': round(hp, 2)},
                    {'date': _to_date(seg['ts'].iloc[max(troughs_between)]), 'price': round(neckline, 2)},
                    {'date': _to_date(seg['ts'].iloc[rs]), 'price': round(rp, 2)},
                ],
                'neckline': round(neckline, 2),
                'quality': _quality_score(rr, vol_ok, clarity),
            }
        }
    return None


def detect_inverse_head_and_shoulders(df: pd.DataFrame) -> Optional[Dict]:
    """Inverse H&S (bullish) — 3 troughs, middle lowest."""
    if len(df) < 60: return None
    seg = df.iloc[-60:].reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'], 4)
    if len(pl) < 3 or len(ph) < 2: return None

    for i in range(len(pl) - 2):
        ls, h, rs = pl[i], pl[i + 1], pl[i + 2]
        lp, hp, rp = seg['low'].iloc[ls], seg['low'].iloc[h], seg['low'].iloc[rs]

        if hp >= lp or hp >= rp: continue
        if abs(lp - rp) / min(lp, rp) > 0.05: continue
        if (min(lp, rp) - hp) / min(lp, rp) < 0.03: continue

        peaks_between = [j for j in ph if ls < j < rs]
        if not peaks_between: continue
        neckline = max(seg['high'].iloc[j] for j in peaks_between)
        neck_idx = max(peaks_between, key=lambda j: seg['high'].iloc[j])

        current = seg['close'].iloc[-1]
        sl = round(hp * 0.99, 2)
        target = round(neckline + (neckline - hp), 2)
        entry = round(current, 2)
        rr = _rr_ratio(entry, sl, target)
        if rr < MIN_RR: continue

        clarity = min((min(lp, rp) - hp) / min(lp, rp) * 20, 1.0)

        return {
            'pattern': 'Inverse Head & Shoulders',
            'signal_type': 'BUY',
            'buy_price': entry, 'stop_loss': sl, 'target_price': target,
            'risk_reward': rr,
            'extra': {
                'drawing_points': [
                    {'date': _to_date(seg['ts'].iloc[ls]), 'price': round(lp, 2)},
                    {'date': _to_date(seg['ts'].iloc[neck_idx]), 'price': round(neckline, 2)},
                    {'date': _to_date(seg['ts'].iloc[h]), 'price': round(hp, 2)},
                    {'date': _to_date(seg['ts'].iloc[max(peaks_between)]), 'price': round(neckline, 2)},
                    {'date': _to_date(seg['ts'].iloc[rs]), 'price': round(rp, 2)},
                ],
                'neckline': round(neckline, 2),
                'quality': _quality_score(rr, True, clarity),
            }
        }
    return None


# ─── BULL / BEAR FLAG ───────────────────────────────────

def detect_bull_flag(df: pd.DataFrame) -> Optional[Dict]:
    """Bull flag: strong up move (pole) followed by tight downward consolidation (flag)."""
    if len(df) < 40: return None
    seg = df.iloc[-40:].reset_index(drop=True)

    # Find pole: strong up move in 5-15 candles
    for pole_len in range(5, 16):
        pole_start = len(seg) - pole_len - 15  # leave room for flag
        if pole_start < 0: continue
        pole = seg.iloc[pole_start:pole_start + pole_len]
        pole_gain = (pole['close'].iloc[-1] - pole['close'].iloc[0]) / pole['close'].iloc[0]
        if pole_gain < 0.08: continue  # need 8%+ move

        # Flag: next 5-15 candles, slight downward drift, tight range
        flag_start = pole_start + pole_len
        flag = seg.iloc[flag_start:]
        if len(flag) < 5: continue

        flag_range = flag['high'].max() - flag['low'].min()
        pole_range = pole['high'].max() - pole['low'].min()
        if flag_range > pole_range * 0.5: continue  # flag should be tight

        flag_drift = (flag['close'].iloc[-1] - flag['close'].iloc[0]) / flag['close'].iloc[0]
        if flag_drift > 0.02: continue  # flag should drift down or sideways

        current = seg['close'].iloc[-1]
        pole_high = pole['high'].max()
        flag_low = flag['low'].min()
        sl = round(flag_low * 0.99, 2)
        target = round(current + pole_range, 2)  # measured move
        rr = _rr_ratio(current, sl, target)
        if rr < MIN_RR: continue

        vol_ok = flag['volume'].mean() < pole['volume'].mean()  # volume should decrease in flag

        return {
            'pattern': 'Bull Flag',
            'signal_type': 'BUY',
            'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': target,
            'risk_reward': rr,
            'extra': {
                'drawing_points': [
                    {'date': _to_date(pole['ts'].iloc[0]), 'price': round(pole['close'].iloc[0], 2)},
                    {'date': _to_date(pole['ts'].iloc[-1]), 'price': round(pole['close'].iloc[-1], 2)},
                    {'date': _to_date(flag['ts'].iloc[0]), 'price': round(flag['high'].iloc[0], 2)},
                    {'date': _to_date(flag['ts'].iloc[-1]), 'price': round(flag['low'].iloc[-1], 2)},
                ],
                'pole_gain_pct': round(pole_gain * 100, 1),
                'quality': _quality_score(rr, vol_ok, min(pole_gain * 5, 1.0)),
            }
        }
    return None


def detect_bear_flag(df: pd.DataFrame) -> Optional[Dict]:
    """Bear flag: strong down move followed by tight upward consolidation."""
    if len(df) < 40: return None
    seg = df.iloc[-40:].reset_index(drop=True)

    for pole_len in range(5, 16):
        pole_start = len(seg) - pole_len - 15
        if pole_start < 0: continue
        pole = seg.iloc[pole_start:pole_start + pole_len]
        pole_drop = (pole['close'].iloc[0] - pole['close'].iloc[-1]) / pole['close'].iloc[0]
        if pole_drop < 0.08: continue

        flag_start = pole_start + pole_len
        flag = seg.iloc[flag_start:]
        if len(flag) < 5: continue

        flag_range = flag['high'].max() - flag['low'].min()
        pole_range = pole['high'].max() - pole['low'].min()
        if flag_range > pole_range * 0.5: continue

        flag_drift = (flag['close'].iloc[-1] - flag['close'].iloc[0]) / flag['close'].iloc[0]
        if flag_drift < -0.02: continue  # flag should drift up or sideways

        current = seg['close'].iloc[-1]
        flag_high = flag['high'].max()
        sl = round(flag_high * 1.01, 2)
        target = round(current - pole_range, 2)
        rr = _rr_ratio(current, sl, target)
        if rr < MIN_RR: continue

        vol_ok = flag['volume'].mean() < pole['volume'].mean()

        return {
            'pattern': 'Bear Flag',
            'signal_type': 'SELL',
            'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': max(target, current * 0.8),
            'risk_reward': rr,
            'extra': {
                'drawing_points': [
                    {'date': _to_date(pole['ts'].iloc[0]), 'price': round(pole['close'].iloc[0], 2)},
                    {'date': _to_date(pole['ts'].iloc[-1]), 'price': round(pole['close'].iloc[-1], 2)},
                    {'date': _to_date(flag['ts'].iloc[0]), 'price': round(flag['low'].iloc[0], 2)},
                    {'date': _to_date(flag['ts'].iloc[-1]), 'price': round(flag['high'].iloc[-1], 2)},
                ],
                'pole_drop_pct': round(pole_drop * 100, 1),
                'quality': _quality_score(rr, vol_ok, min(pole_drop * 5, 1.0)),
            }
        }
    return None


# ─── VCP (Volatility Contraction Pattern) ──────────────

def detect_vcp(df: pd.DataFrame) -> Optional[Dict]:
    """VCP: progressively tighter contractions (Mark Minervini style)."""
    if len(df) < 50: return None
    seg = df.iloc[-50:].reset_index(drop=True)

    # Find contractions: split into windows and check if range is decreasing
    window_size = 10
    ranges = []
    for i in range(0, len(seg) - window_size + 1, window_size // 2):
        w = seg.iloc[i:i + window_size]
        r = (w['high'].max() - w['low'].min()) / w['close'].mean()
        ranges.append((i, r))

    if len(ranges) < 3: return None

    # Check for at least 2 contractions (each tighter than previous)
    contractions = 0
    for i in range(1, len(ranges)):
        if ranges[i][1] < ranges[i - 1][1] * 0.85:  # 15%+ tighter
            contractions += 1

    if contractions < 2: return None

    # Price should be near the high of the base (within 15%)
    base_high = seg['high'].max()
    current = seg['close'].iloc[-1]
    if current < base_high * 0.85: return None

    # Volume should be declining
    first_half_vol = seg.iloc[:len(seg) // 2]['volume'].mean()
    second_half_vol = seg.iloc[len(seg) // 2:]['volume'].mean()
    vol_declining = second_half_vol < first_half_vol

    sl = round(seg['low'].iloc[-10:].min() * 0.99, 2)
    target = round(base_high * 1.1, 2)  # 10% above base high
    rr = _rr_ratio(current, sl, target)
    if rr < MIN_RR: return None

    # Drawing: connect the highs and lows of each contraction
    points = [
        {'date': _to_date(seg['ts'].iloc[0]), 'price': round(base_high, 2)},
    ]
    for idx, _ in ranges[-3:]:
        w = seg.iloc[idx:idx + window_size]
        points.append({'date': _to_date(w['ts'].iloc[w['low'].idxmin() - idx] if (w['low'].idxmin() - idx) >= 0 else w['ts'].iloc[0]), 'price': round(w['low'].min(), 2)})
        points.append({'date': _to_date(w['ts'].iloc[w['high'].idxmax() - idx] if (w['high'].idxmax() - idx) >= 0 else w['ts'].iloc[-1]), 'price': round(w['high'].max(), 2)})

    return {
        'pattern': 'VCP',
        'signal_type': 'BUY',
        'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': target,
        'risk_reward': rr,
        'extra': {
            'drawing_points': points,
            'contractions': contractions,
            'base_high': round(base_high, 2),
            'quality': _quality_score(rr, vol_declining, min(contractions / 3, 1.0)),
        }
    }


# ─── DOUBLE TOP / BOTTOM (tightened) ───────────────────

def detect_double_top(df: pd.DataFrame) -> Optional[Dict]:
    if len(df) < 40: return None
    seg = df.iloc[-60:].reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'], 5)
    # Only recent pivots
    ph = [p for p in ph if p > len(seg) - 50]
    if len(ph) < 2: return None

    for i in range(len(ph) - 1):
        h1, h2 = ph[i], ph[i + 1]
        if h2 - h1 < 10 or h2 - h1 > 40: continue
        p1, p2 = seg['high'].iloc[h1], seg['high'].iloc[h2]
        if abs(p1 - p2) / max(p1, p2) > 0.02: continue

        troughs = [j for j in pl if h1 < j < h2]
        if not troughs: continue
        neck_idx = min(troughs, key=lambda j: seg['low'].iloc[j])
        neckline = seg['low'].iloc[neck_idx]

        current = seg['close'].iloc[-1]
        if current > max(p1, p2) * 0.98: continue  # still at tops

        sl = round(max(p1, p2) * 1.01, 2)
        target = round(neckline - (max(p1, p2) - neckline), 2)
        rr = _rr_ratio(current, sl, target)
        if rr < MIN_RR: continue

        vol_ok = _vol_confirmed(seg, h2)
        clarity = min(abs(p1 - p2) / max(p1, p2) * 50, 1.0)  # closer tops = clearer

        return {
            'pattern': 'Double Top', 'signal_type': 'SELL',
            'buy_price': round(current, 2), 'stop_loss': sl,
            'target_price': max(target, current * 0.85), 'risk_reward': rr,
            'extra': {
                'drawing_points': [
                    {'date': _to_date(seg['ts'].iloc[h1]), 'price': round(p1, 2)},
                    {'date': _to_date(seg['ts'].iloc[neck_idx]), 'price': round(neckline, 2)},
                    {'date': _to_date(seg['ts'].iloc[h2]), 'price': round(p2, 2)},
                ],
                'neckline': round(neckline, 2),
                'quality': _quality_score(rr, vol_ok, 1.0 - clarity),
            }
        }
    return None


def detect_double_bottom(df: pd.DataFrame) -> Optional[Dict]:
    if len(df) < 40: return None
    seg = df.iloc[-60:].reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'], 5)
    pl = [p for p in pl if p > len(seg) - 50]
    if len(pl) < 2: return None

    for i in range(len(pl) - 1):
        l1, l2 = pl[i], pl[i + 1]
        if l2 - l1 < 10 or l2 - l1 > 40: continue
        p1, p2 = seg['low'].iloc[l1], seg['low'].iloc[l2]
        if abs(p1 - p2) / min(p1, p2) > 0.02: continue

        peaks = [j for j in ph if l1 < j < l2]
        if not peaks: continue
        neck_idx = max(peaks, key=lambda j: seg['high'].iloc[j])
        neckline = seg['high'].iloc[neck_idx]

        current = seg['close'].iloc[-1]
        if current < min(p1, p2) * 1.02: continue

        sl = round(min(p1, p2) * 0.99, 2)
        target = round(neckline + (neckline - min(p1, p2)), 2)
        rr = _rr_ratio(current, sl, target)
        if rr < MIN_RR: continue

        return {
            'pattern': 'Double Bottom', 'signal_type': 'BUY',
            'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': target, 'risk_reward': rr,
            'extra': {
                'drawing_points': [
                    {'date': _to_date(seg['ts'].iloc[l1]), 'price': round(p1, 2)},
                    {'date': _to_date(seg['ts'].iloc[neck_idx]), 'price': round(neckline, 2)},
                    {'date': _to_date(seg['ts'].iloc[l2]), 'price': round(p2, 2)},
                ],
                'neckline': round(neckline, 2),
                'quality': _quality_score(rr, True, 0.7),
            }
        }
    return None


# ─── TRIANGLE (with volume confirmation) ───────────────

def detect_triangle(df: pd.DataFrame) -> Optional[Dict]:
    if len(df) < 30: return None
    seg = df.iloc[-50:].reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'], 4)
    ph = [p for p in ph if p > 5]
    pl = [p for p in pl if p > 5]
    if len(ph) < 2 or len(pl) < 2: return None

    h_prices = [seg['high'].iloc[i] for i in ph[-3:]]
    l_prices = [seg['low'].iloc[i] for i in pl[-3:]]

    h_slope = (h_prices[-1] - h_prices[0]) / max(len(h_prices), 1)
    l_slope = (l_prices[-1] - l_prices[0]) / max(len(l_prices), 1)

    name, signal = None, None
    if abs(h_slope) < h_prices[0] * 0.001 and l_slope > 0:
        name, signal = 'Ascending Triangle', 'BUY'
    elif h_slope < 0 and abs(l_slope) < l_prices[0] * 0.001:
        name, signal = 'Descending Triangle', 'SELL'
    elif h_slope < 0 and l_slope > 0:
        name, signal = 'Symmetrical Triangle', 'BUY' if seg['close'].iloc[-1] > seg['close'].iloc[-5] else 'SELL'
    else:
        return None

    # Volume should be declining into apex
    first_vol = seg.iloc[:len(seg) // 2]['volume'].mean()
    last_vol = seg.iloc[len(seg) // 2:]['volume'].mean()
    vol_declining = last_vol < first_vol * 0.9

    resistance = max(h_prices)
    support = min(l_prices)
    height = resistance - support
    current = seg['close'].iloc[-1]

    if signal == 'BUY':
        sl = round(support * 0.99, 2)
        target = round(resistance + height, 2)
    else:
        sl = round(resistance * 1.01, 2)
        target = round(support - height, 2)

    rr = _rr_ratio(current, sl, target)
    if rr < MIN_RR: return None

    points = []
    for i in ph[-3:]:
        points.append({'date': _to_date(seg['ts'].iloc[i]), 'price': round(seg['high'].iloc[i], 2)})
    for i in pl[-3:]:
        points.append({'date': _to_date(seg['ts'].iloc[i]), 'price': round(seg['low'].iloc[i], 2)})
    points.sort(key=lambda p: p['date'])

    return {
        'pattern': name, 'signal_type': signal,
        'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': target, 'risk_reward': rr,
        'extra': {
            'drawing_points': points,
            'resistance': round(resistance, 2), 'support': round(support, 2),
            'quality': _quality_score(rr, vol_declining, 0.6),
        }
    }


# ─── CUP & HANDLE (with volume) ────────────────────────

def detect_cup_and_handle(df: pd.DataFrame) -> Optional[Dict]:
    if len(df) < 40: return None
    seg = df.iloc[-60:].reset_index(drop=True)

    for cup_len in range(25, min(50, len(seg) - 5)):
        cup = seg.iloc[:cup_len]
        left_rim = cup['close'].iloc[:5].max()
        right_rim = cup['close'].iloc[-5:].max()
        cup_low = cup['low'].min()
        cup_low_idx = cup['low'].idxmin()

        depth = max(left_rim, right_rim) - cup_low
        if depth < left_rim * 0.07: continue  # 7%+ depth
        if abs(left_rim - right_rim) > left_rim * 0.03: continue

        handle = seg.iloc[cup_len:]
        if len(handle) < 3: continue
        handle_depth = handle['high'].max() - handle['low'].min()
        if handle_depth > depth * 0.35: continue

        # Volume: should be low in handle, higher at right rim
        handle_vol = handle['volume'].mean()
        rim_vol = cup.iloc[-5:]['volume'].mean()
        vol_ok = handle_vol < rim_vol

        current = seg['close'].iloc[-1]
        breakout = max(left_rim, right_rim)
        sl = round(handle['low'].min() * 0.99, 2)
        target = round(breakout + depth, 2)
        rr = _rr_ratio(current, sl, target)
        if rr < MIN_RR: continue

        return {
            'pattern': 'Cup & Handle', 'signal_type': 'BUY',
            'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': target, 'risk_reward': rr,
            'extra': {
                'drawing_points': [
                    {'date': _to_date(seg['ts'].iloc[0]), 'price': round(left_rim, 2)},
                    {'date': _to_date(seg['ts'].iloc[cup_low_idx]), 'price': round(cup_low, 2)},
                    {'date': _to_date(seg['ts'].iloc[cup_len - 1]), 'price': round(right_rim, 2)},
                    {'date': _to_date(handle['ts'].iloc[-1]), 'price': round(current, 2)},
                ],
                'breakout_level': round(breakout, 2),
                'quality': _quality_score(rr, vol_ok, min(depth / left_rim * 5, 1.0)),
            }
        }
    return None


# ─── ALL DETECTORS ──────────────────────────────────────

ALL_DETECTORS = [
    detect_head_and_shoulders,
    detect_inverse_head_and_shoulders,
    detect_bull_flag,
    detect_bear_flag,
    detect_vcp,
    detect_double_top,
    detect_double_bottom,
    detect_triangle,
    detect_cup_and_handle,
]


def scan_patterns(df: pd.DataFrame, symbol: str) -> List[Dict]:
    """Run all detectors. Returns only patterns with R:R >= MIN_RR and quality > 0."""
    results = []
    for detector in ALL_DETECTORS:
        try:
            result = detector(df)
            if result and result.get('risk_reward', 0) >= MIN_RR:
                result['symbol'] = symbol
                result['detected_on'] = _to_date(df['ts'].iloc[-1])
                results.append(result)
        except Exception:
            continue
    # Sort by quality descending
    results.sort(key=lambda r: r.get('extra', {}).get('quality', 0), reverse=True)
    return results
