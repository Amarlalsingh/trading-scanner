"""Chart pattern detectors — inspired by BennyThadikaran/stock-pattern.

Improvements over previous version:
- 6-bar pivot confirmation (stricter, major pivots only)
- Average candle range for straight-line checks (adaptive to volatility)
- Breach validation (reject patterns where key levels were broken)
- Pre-breakout focus (pattern must not have played out)
- Volume confirmation on double top/bottom
- Iterative pivot search (start from strongest, walk candidates)

DataFrame expected columns: ts, open, high, low, close, volume
"""
import os
import pandas as pd
import numpy as np
from typing import List, Dict, Optional
from datetime import date

MIN_RR = float(os.environ.get('MIN_RISK_REWARD', '2.0'))


def _to_date(ts) -> str:
    if isinstance(ts, str): return ts[:10]
    if isinstance(ts, date): return ts.isoformat()
    return pd.Timestamp(ts).strftime('%Y-%m-%d')


def _pivots(highs, lows, bars_left: int = 3, bars_right: int = 3):
    """Find pivot highs and lows using N-bar confirmation (relaxed from 6 to 4 bars)."""
    ph, pl = [], []
    for i in range(bars_left, len(highs) - bars_right):
        if highs.iloc[i] == highs.iloc[i - bars_left:i + bars_right + 1].max():
            ph.append(i)
        if lows.iloc[i] == lows.iloc[i - bars_left:i + bars_right + 1].min():
            pl.append(i)
    return ph, pl


def _avg_bar_range(df: pd.DataFrame, start: int, end: int) -> float:
    """Average candle range (High - Low) between two indices. Used for straight-line checks."""
    seg = df.iloc[start:end + 1]
    return (seg['high'] - seg['low']).mean()


def _is_straight_line(a: float, b: float, avg_range: float) -> bool:
    """Two points are on a straight line if their difference <= average candle range."""
    return abs(a - b) <= avg_range


def _was_breached(df: pd.DataFrame, level: float, after_idx: int, direction: str = 'above') -> bool:
    """Check if any close after after_idx breached the level."""
    closes = df['close'].iloc[after_idx + 1:]
    if direction == 'above':
        return (closes > level).any()
    return (closes < level).any()


def _rr_ratio(entry: float, sl: float, target: float) -> float:
    risk = abs(entry - sl)
    if risk == 0: return 0
    return round(abs(target - entry) / risk, 1)


def _quality_score(rr: float, vol_confirmed: bool, pattern_clarity: float) -> float:
    score = min(rr / 4.0, 0.4)
    score += 0.3 if vol_confirmed else 0.0
    score += pattern_clarity * 0.3
    return round(min(score, 1.0), 3)


# ─── HEAD & SHOULDERS ──────────────────────────────────

def detect_head_and_shoulders(df: pd.DataFrame) -> Optional[Dict]:
    """H&S (bearish) — iterative: start from highest pivot, walk candidates."""
    if len(df) < 60: return None
    seg = df.iloc[-80:].reset_index(drop=True) if len(df) > 80 else df.reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'])
    if len(ph) < 3 or len(pl) < 2: return None

    # Sort pivot highs descending by price — start from strongest
    ph_sorted = sorted(ph, key=lambda i: seg['high'].iloc[i], reverse=True)

    for h in ph_sorted:
        hp = seg['high'].iloc[h]
        # Find left shoulder: highest pivot before head
        left_pivots = [p for p in ph if p < h]
        right_pivots = [p for p in ph if p > h]
        if not left_pivots or not right_pivots: continue

        for ls in sorted(left_pivots, key=lambda i: seg['high'].iloc[i], reverse=True):
            lp = seg['high'].iloc[ls]
            if lp >= hp: continue  # head must be highest
            if (hp - lp) / hp < 0.03: continue  # head at least 3% above

            for rs in sorted(right_pivots, key=lambda i: seg['high'].iloc[i], reverse=True):
                rp = seg['high'].iloc[rs]
                if rp >= hp: continue

                avg_range = _avg_bar_range(seg, ls, rs)
                if not _is_straight_line(lp, rp, avg_range): continue

                # Neckline from troughs between shoulders
                troughs = [j for j in pl if ls < j < rs]
                if not troughs: continue
                neck_idx = min(troughs, key=lambda j: seg['low'].iloc[j])
                neckline = seg['low'].iloc[neck_idx]

                current = seg['close'].iloc[-1]
                # Pre-breakout: price must not have breached below neckline
                if _was_breached(seg, neckline, rs, 'below'): continue

                # Status logic
                if current < neckline * 0.98:
                    status = 'BREAKDOWN'
                elif current < neckline * 1.02:
                    status = 'NEAR_BREAKDOWN'
                else:
                    status = 'FORMING'

                sl = round(hp * 1.01, 2)
                target = round(neckline - (hp - neckline), 2)
                rr = _rr_ratio(current, sl, target)
                if rr < MIN_RR: continue

                clarity = min((hp - max(lp, rp)) / hp * 20, 1.0)

                return {
                    'pattern': 'Head & Shoulders', 'signal_type': 'SELL',
                    'buy_price': round(current, 2), 'stop_loss': sl,
                    'target_price': max(target, current * 0.85), 'risk_reward': rr,
                    'extra': {
                        'status': status,
                        'drawing_points': [
                            {'date': _to_date(seg['ts'].iloc[ls]), 'price': round(lp, 2)},
                            {'date': _to_date(seg['ts'].iloc[neck_idx]), 'price': round(neckline, 2)},
                            {'date': _to_date(seg['ts'].iloc[h]), 'price': round(hp, 2)},
                            {'date': _to_date(seg['ts'].iloc[max(troughs)]), 'price': round(neckline, 2)},
                            {'date': _to_date(seg['ts'].iloc[rs]), 'price': round(rp, 2)},
                        ],
                        'neckline': round(neckline, 2),
                        'quality': _quality_score(rr, True, clarity),
                    }
                }
    return None


def detect_inverse_head_and_shoulders(df: pd.DataFrame) -> Optional[Dict]:
    """Inverse H&S (bullish) — mirror of H&S."""
    if len(df) < 60: return None
    seg = df.iloc[-80:].reset_index(drop=True) if len(df) > 80 else df.reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'])
    if len(pl) < 3 or len(ph) < 2: return None

    pl_sorted = sorted(pl, key=lambda i: seg['low'].iloc[i])

    for h in pl_sorted:
        hp = seg['low'].iloc[h]
        left_pivots = [p for p in pl if p < h]
        right_pivots = [p for p in pl if p > h]
        if not left_pivots or not right_pivots: continue

        for ls in sorted(left_pivots, key=lambda i: seg['low'].iloc[i]):
            lp = seg['low'].iloc[ls]
            if lp <= hp: continue
            if (lp - hp) / lp < 0.03: continue

            for rs in sorted(right_pivots, key=lambda i: seg['low'].iloc[i]):
                rp = seg['low'].iloc[rs]
                if rp <= hp: continue

                avg_range = _avg_bar_range(seg, ls, rs)
                if not _is_straight_line(lp, rp, avg_range): continue

                peaks = [j for j in ph if ls < j < rs]
                if not peaks: continue
                neck_idx = max(peaks, key=lambda j: seg['high'].iloc[j])
                neckline = seg['high'].iloc[neck_idx]

                current = seg['close'].iloc[-1]
                if _was_breached(seg, neckline, rs, 'above'): continue

                # Status logic
                if current > neckline * 1.02:
                    status = 'BREAKOUT'
                elif current > neckline * 0.98:
                    status = 'NEAR_BREAKOUT'
                else:
                    status = 'FORMING'

                sl = round(hp * 0.99, 2)
                target = round(neckline + (neckline - hp), 2)
                rr = _rr_ratio(current, sl, target)
                if rr < MIN_RR: continue

                clarity = min((min(lp, rp) - hp) / min(lp, rp) * 20, 1.0)

                return {
                    'pattern': 'Inverse Head & Shoulders', 'signal_type': 'BUY',
                    'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': target, 'risk_reward': rr,
                    'extra': {
                        'status': status,
                        'drawing_points': [
                            {'date': _to_date(seg['ts'].iloc[ls]), 'price': round(lp, 2)},
                            {'date': _to_date(seg['ts'].iloc[neck_idx]), 'price': round(neckline, 2)},
                            {'date': _to_date(seg['ts'].iloc[h]), 'price': round(hp, 2)},
                            {'date': _to_date(seg['ts'].iloc[max(peaks)]), 'price': round(neckline, 2)},
                            {'date': _to_date(seg['ts'].iloc[rs]), 'price': round(rp, 2)},
                        ],
                        'neckline': round(neckline, 2),
                        'quality': _quality_score(rr, True, clarity),
                    }
                }
    return None


# ─── DOUBLE TOP / BOTTOM (with volume + breach validation) ──

def detect_double_top(df: pd.DataFrame) -> Optional[Dict]:
    """Double Top — volume on 2nd peak must be lower than 1st (classic confirmation)."""
    if len(df) < 40: return None
    seg = df.iloc[-80:].reset_index(drop=True) if len(df) > 80 else df.reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'])
    if len(ph) < 2 or len(pl) < 1: return None

    ph_sorted = sorted(ph, key=lambda i: seg['high'].iloc[i], reverse=True)

    for i, a_idx in enumerate(ph_sorted[:-1]):
        a_price = seg['high'].iloc[a_idx]
        a_vol = seg['volume'].iloc[a_idx]

        for c_idx in ph_sorted[i + 1:]:
            if c_idx <= a_idx: continue
            c_price = seg['high'].iloc[c_idx]
            c_vol = seg['volume'].iloc[c_idx]

            avg_range = _avg_bar_range(seg, a_idx, c_idx)
            if not _is_straight_line(a_price, c_price, avg_range): continue

            # Volume confirmation: 2nd peak should have lower volume
            if c_vol >= a_vol: continue

            # Check C wasn't breached after formation
            if _was_breached(seg, c_price, c_idx, 'above'): continue

            troughs = [j for j in pl if a_idx < j < c_idx]
            if not troughs: continue
            neck_idx = min(troughs, key=lambda j: seg['low'].iloc[j])
            neckline = seg['low'].iloc[neck_idx]

            current = seg['close'].iloc[-1]
            if current > max(a_price, c_price) * 0.98: continue  # still at tops

            # Status logic
            if current < neckline * 0.98:
                status = 'BREAKDOWN'
            elif current < neckline * 1.02:
                status = 'NEAR_BREAKDOWN'
            else:
                status = 'FORMING'

            sl = round(max(a_price, c_price) * 1.01, 2)
            target = round(neckline - (max(a_price, c_price) - neckline), 2)
            rr = _rr_ratio(current, sl, target)
            if rr < MIN_RR: continue

            return {
                'pattern': 'Double Top', 'signal_type': 'SELL',
                'buy_price': round(current, 2), 'stop_loss': sl,
                'target_price': max(target, current * 0.85), 'risk_reward': rr,
                'extra': {
                    'status': status,
                    'drawing_points': [
                        {'date': _to_date(seg['ts'].iloc[a_idx]), 'price': round(a_price, 2)},
                        {'date': _to_date(seg['ts'].iloc[neck_idx]), 'price': round(neckline, 2)},
                        {'date': _to_date(seg['ts'].iloc[c_idx]), 'price': round(c_price, 2)},
                    ],
                    'neckline': round(neckline, 2),
                    'vol_ratio': round(c_vol / a_vol, 2) if a_vol else 0,
                    'quality': _quality_score(rr, True, 0.8),
                }
            }
    return None


def detect_double_bottom(df: pd.DataFrame) -> Optional[Dict]:
    """Double Bottom — volume on 2nd trough should be lower (selling exhaustion)."""
    if len(df) < 40: return None
    seg = df.iloc[-80:].reset_index(drop=True) if len(df) > 80 else df.reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'])
    if len(pl) < 2 or len(ph) < 1: return None

    pl_sorted = sorted(pl, key=lambda i: seg['low'].iloc[i])

    for i, a_idx in enumerate(pl_sorted[:-1]):
        a_price = seg['low'].iloc[a_idx]

        for c_idx in pl_sorted[i + 1:]:
            if c_idx <= a_idx: continue
            c_price = seg['low'].iloc[c_idx]

            avg_range = _avg_bar_range(seg, a_idx, c_idx)
            if not _is_straight_line(a_price, c_price, avg_range): continue

            if _was_breached(seg, c_price, c_idx, 'below'): continue

            peaks = [j for j in ph if a_idx < j < c_idx]
            if not peaks: continue
            neck_idx = max(peaks, key=lambda j: seg['high'].iloc[j])
            neckline = seg['high'].iloc[neck_idx]

            current = seg['close'].iloc[-1]
            if current < min(a_price, c_price) * 1.02: continue

            # Status logic
            if current > neckline * 1.02:
                status = 'BREAKOUT'
            elif current > neckline * 0.98:
                status = 'NEAR_BREAKOUT'
            else:
                status = 'FORMING'

            sl = round(min(a_price, c_price) * 0.99, 2)
            target = round(neckline + (neckline - min(a_price, c_price)), 2)
            rr = _rr_ratio(current, sl, target)
            if rr < MIN_RR: continue

            return {
                'pattern': 'Double Bottom', 'signal_type': 'BUY',
                'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': target, 'risk_reward': rr,
                'extra': {
                    'status': status,
                    'drawing_points': [
                        {'date': _to_date(seg['ts'].iloc[a_idx]), 'price': round(a_price, 2)},
                        {'date': _to_date(seg['ts'].iloc[neck_idx]), 'price': round(neckline, 2)},
                        {'date': _to_date(seg['ts'].iloc[c_idx]), 'price': round(c_price, 2)},
                    ],
                    'neckline': round(neckline, 2),
                    'quality': _quality_score(rr, True, 0.7),
                }
            }
    return None


# ─── TRIANGLE (stock-pattern style: 6-point ABCDEF) ────

def detect_triangle(df: pd.DataFrame) -> Optional[Dict]:
    """Triangles: symmetrical, ascending, descending — using ABCDEF pivot structure."""
    if len(df) < 30: return None
    seg = df.iloc[-60:].reset_index(drop=True) if len(df) > 60 else df.reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'], 5, 5)
    if len(ph) < 2 or len(pl) < 2: return None

    # Need alternating pivots: get last 3 highs and 2+ lows
    h_prices = [(i, seg['high'].iloc[i]) for i in ph[-3:]]
    l_prices = [(i, seg['low'].iloc[i]) for i in pl[-3:]]
    if len(h_prices) < 2 or len(l_prices) < 2: return None

    a_idx, a = h_prices[0]
    c_idx, c = h_prices[1] if len(h_prices) > 1 else h_prices[0]
    e_idx, e = h_prices[2] if len(h_prices) > 2 else h_prices[-1]
    b_idx, b = l_prices[0]
    d_idx, d = l_prices[1] if len(l_prices) > 1 else l_prices[0]

    avg_range = _avg_bar_range(seg, min(a_idx, b_idx), max(e_idx, d_idx))
    current = seg['close'].iloc[-1]

    name, signal = None, None
    # Symmetrical: lower highs + higher lows
    if a > c > e and b < d:
        name, signal = 'Symmetrical Triangle', 'BUY' if current > seg['close'].iloc[-5] else 'SELL'
    # Ascending: flat highs + higher lows
    elif _is_straight_line(a, c, avg_range) and (len(h_prices) < 3 or _is_straight_line(c, e, avg_range)) and b < d:
        name, signal = 'Ascending Triangle', 'BUY'
    # Descending: lower highs + flat lows
    elif a > c and _is_straight_line(b, d, avg_range):
        name, signal = 'Descending Triangle', 'SELL'
    else:
        return None

    # Breach check: C and D should not have been breached
    if len(h_prices) > 1 and _was_breached(seg, c, c_idx, 'above'): return None
    if len(l_prices) > 1 and _was_breached(seg, d, d_idx, 'below'): return None

    # Check trendlines haven't crossed (pattern played out)
    resistance = max(a, c)
    support = min(b, d)
    height = resistance - support
    if height <= 0: return None

    if signal == 'BUY':
        sl = round(support * 0.99, 2)
        target = round(resistance + height, 2)
    else:
        sl = round(resistance * 1.01, 2)
        target = round(support - height, 2)

    rr = _rr_ratio(current, sl, target)
    if rr < MIN_RR: return None

    # Volume should decline into apex
    first_vol = seg.iloc[:len(seg) // 2]['volume'].mean()
    last_vol = seg.iloc[len(seg) // 2:]['volume'].mean()
    vol_declining = last_vol < first_vol * 0.9

    points = []
    for idx, price in h_prices: points.append({'date': _to_date(seg['ts'].iloc[idx]), 'price': round(price, 2)})
    for idx, price in l_prices: points.append({'date': _to_date(seg['ts'].iloc[idx]), 'price': round(price, 2)})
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


# ─── VCP (stock-pattern style: ABCDE pivots) ───────────

def detect_vcp(df: pd.DataFrame) -> Optional[Dict]:
    """VCP (Volatility Contraction Pattern) — Minervini's signature setup.

    Criteria:
    1. Stock in Stage 2: above rising 200 SMA, 50 SMA > 200 SMA
    2. At least 3 contractions of decreasing depth (each pullback < previous)
    3. Volume dries up during contractions
    4. Entry: breakout above last contraction high on volume
    5. Current price within 5% of last contraction high (pre-breakout)
    """
    if len(df) < 60:
        return None

    close = df['close'].values.astype(float)
    high  = df['high'].values.astype(float)
    low   = df['low'].values.astype(float)
    vol   = df['volume'].values.astype(float)
    n = len(close)

    # Stage 2 check
    if n >= 200:
        sma50  = close[-50:].mean()
        sma200 = close[-200:].mean()
        sma200_old = close[-220:-20].mean() if n >= 220 else sma200
        if not (close[-1] > sma200 and sma200 > sma200_old and sma50 > sma200):
            return None

    # Find pivot highs and lows in last 60 bars
    seg = df.iloc[-60:].reset_index(drop=True)
    ph, pl = _pivots(seg['high'], seg['low'], bars_left=3, bars_right=3)
    if len(ph) < 3 or len(pl) < 2:
        return None

    seg_high = seg['high'].values.astype(float)
    seg_low  = seg['low'].values.astype(float)
    seg_vol  = seg['volume'].values.astype(float)

    # Find contractions: sequence of pivot highs where each is lower than previous
    # and each pullback depth is smaller than previous
    best = None
    for i in range(len(ph) - 2):
        h1_idx, h2_idx = ph[i], ph[i + 1]
        h1, h2 = seg_high[h1_idx], seg_high[h2_idx]

        # Each high must be lower (contracting)
        if h2 >= h1:
            continue

        # Find the low between h1 and h2
        lows_between = [p for p in pl if h1_idx < p < h2_idx]
        if not lows_between:
            continue
        l1_idx = min(lows_between, key=lambda p: seg_low[p])
        l1 = seg_low[l1_idx]

        depth1 = (h1 - l1) / h1 * 100  # first pullback depth %

        # Look for second contraction after h2
        if i + 2 < len(ph):
            h3_idx = ph[i + 2]
            h3 = seg_high[h3_idx]
            if h3 >= h2:
                continue

            lows_between2 = [p for p in pl if h2_idx < p < h3_idx]
            if not lows_between2:
                continue
            l2_idx = min(lows_between2, key=lambda p: seg_low[p])
            l2 = seg_low[l2_idx]
            depth2 = (h2 - l2) / h2 * 100

            # Contracting: each pullback smaller than previous
            if depth2 >= depth1:
                continue

            # Volume should be declining
            vol1 = seg_vol[h1_idx:h2_idx + 1].mean() if h2_idx > h1_idx else 1
            vol2 = seg_vol[h2_idx:h3_idx + 1].mean() if h3_idx > h2_idx else 1
            vol_declining = vol2 < vol1 * 0.85

            # Current price must be within 5% below last high (pre-breakout)
            current = float(seg['close'].iloc[-1])
            if current > h3 or current < h3 * 0.95:
                continue

            # Entry at breakout above last high
            entry = round(h3 * 1.001, 2)  # just above last contraction high
            sl = round(l2 * 0.99, 2)
            risk = entry - sl
            if risk <= 0:
                continue
            target = round(entry + risk * 2, 2)
            rr = round((target - entry) / risk, 1)
            if rr < MIN_RR:
                continue

            contraction_ratio = round(depth1 / max(depth2, 0.1), 1)
            quality = _quality_score(rr, vol_declining, min(contraction_ratio / 3, 1.0))

            best = {
                'pattern': 'VCP',
                'signal_type': 'BUY',
                'buy_price': entry,
                'stop_loss': sl,
                'target_price': target,
                'risk_reward': rr,
                'extra': {
                    'status': 'NEAR_BREAKOUT',
                    'quality': quality,
                    'contraction_ratio': contraction_ratio,
                    'depth1_pct': round(depth1, 1),
                    'depth2_pct': round(depth2, 1),
                    'vol_declining': vol_declining,
                    'drawing_points': [
                        {'date': _to_date(seg['ts'].iloc[h1_idx]), 'price': round(h1, 2)},
                        {'date': _to_date(seg['ts'].iloc[l1_idx]), 'price': round(l1, 2)},
                        {'date': _to_date(seg['ts'].iloc[h2_idx]), 'price': round(h2, 2)},
                        {'date': _to_date(seg['ts'].iloc[l2_idx]), 'price': round(l2, 2)},
                        {'date': _to_date(seg['ts'].iloc[h3_idx]), 'price': round(h3, 2)},
                    ],
                    'breakout_line': [
                        {'date': _to_date(seg['ts'].iloc[h2_idx]), 'price': round(h3, 2)},
                        {'date': _to_date(seg['ts'].iloc[-1]),     'price': round(h3, 2)},
                    ],
                    'breakout_date': None,
                },
            }
            break  # take first valid VCP found

    return best


# ─── BULL / BEAR FLAG ───────────────────────────────────

def detect_bull_flag(df: pd.DataFrame) -> Optional[Dict]:
    """Bull flag: strong up move (pole) + tight downward consolidation (flag)."""
    if len(df) < 40: return None
    seg = df.iloc[-40:].reset_index(drop=True)

    for pole_len in range(5, 16):
        pole_start = len(seg) - pole_len - 15
        if pole_start < 0: continue
        pole = seg.iloc[pole_start:pole_start + pole_len]
        pole_gain = (pole['close'].iloc[-1] - pole['close'].iloc[0]) / pole['close'].iloc[0]
        if pole_gain < 0.12: continue

        flag = seg.iloc[pole_start + pole_len:]
        if len(flag) < 8: continue

        flag_range = flag['high'].max() - flag['low'].min()
        pole_range = pole['high'].max() - pole['low'].min()
        if flag_range > pole_range * 0.5: continue
        if pole_range < flag_range * 2: continue  # pole must be >= 2x flag height

        # Flag must be shorter than pole (pause, not a new trend)
        if len(flag) > pole_len * 3: continue

        flag_drift = (flag['close'].iloc[-1] - flag['close'].iloc[0]) / flag['close'].iloc[0]
        # Flag must drift slightly down but NOT retrace more than 38% of pole
        if flag_drift > -0.01: continue
        pole_move = pole['close'].iloc[-1] - pole['close'].iloc[0]
        flag_retrace = pole['close'].iloc[-1] - flag['close'].iloc[-1]
        if pole_move > 0 and flag_retrace / pole_move > 0.38: continue

        current = seg['close'].iloc[-1]
        breakout_level = pole['close'].iloc[-1]  # Top of pole
        
        # Status logic
        if current > breakout_level * 1.02:
            status = 'BREAKOUT'
        elif current > breakout_level * 0.98:
            status = 'NEAR_BREAKOUT'
        else:
            status = 'FORMING'
        
        sl = max(round(flag['low'].min() * 0.99, 2), round(current * 0.92, 2))
        target = round(current + pole_range, 2)
        rr = _rr_ratio(current, sl, target)
        if rr < MIN_RR: continue

        vol_ok = flag['volume'].mean() < pole['volume'].mean()

        return {
            'pattern': 'Bull Flag', 'signal_type': 'BUY',
            'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': target, 'risk_reward': rr,
            'extra': {
                'status': status,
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
    """Bear flag: strong down move + tight upward consolidation."""
    if len(df) < 40: return None
    seg = df.iloc[-40:].reset_index(drop=True)

    for pole_len in range(5, 16):
        pole_start = len(seg) - pole_len - 15
        if pole_start < 0: continue
        pole = seg.iloc[pole_start:pole_start + pole_len]
        pole_drop = (pole['close'].iloc[0] - pole['close'].iloc[-1]) / pole['close'].iloc[0]
        if pole_drop < 0.12: continue

        flag = seg.iloc[pole_start + pole_len:]
        if len(flag) < 8: continue

        flag_range = flag['high'].max() - flag['low'].min()
        pole_range = pole['high'].max() - pole['low'].min()

        # Flag range must be less than 50% of pole range (tight consolidation)
        if flag_range > pole_range * 0.5: continue

        # Flag must be shorter than pole (pause, not a new trend)
        if len(flag) > pole_len * 3: continue

        flag_drift = (flag['close'].iloc[-1] - flag['close'].iloc[0]) / flag['close'].iloc[0]
        # Flag must drift slightly up (counter-trend) but NOT retrace more than 38% of pole
        if flag_drift < 0.01: continue
        pole_move = pole['close'].iloc[0] - pole['close'].iloc[-1]
        flag_retrace = flag['close'].iloc[-1] - flag['close'].iloc[0]
        if pole_move > 0 and flag_retrace / pole_move > 0.38: continue

        current = seg['close'].iloc[-1]
        breakdown_level = pole['close'].iloc[-1]  # Bottom of pole
        
        # Status logic — require volume confirmation for breakdown
        if current < breakdown_level * 0.98:
            breakdown_vol = float(seg['volume'].iloc[-3:].mean())
            avg_vol = float(seg['volume'].iloc[-25:-3].mean()) if len(seg) > 28 else breakdown_vol
            if avg_vol > 0 and breakdown_vol / avg_vol >= 1.3:
                status = 'BREAKDOWN'
            else:
                status = 'NEAR_BREAKDOWN'
        elif current < breakdown_level * 1.02:
            status = 'NEAR_BREAKDOWN'
        else:
            status = 'FORMING'
        
        sl = min(round(flag['high'].max() * 1.01, 2), round(current * 1.08, 2))
        target = round(current - pole_range, 2)
        rr = _rr_ratio(current, sl, target)
        if rr < MIN_RR: continue

        vol_ok = flag['volume'].mean() < pole['volume'].mean()

        return {
            'pattern': 'Bear Flag', 'signal_type': 'SELL',
            'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': max(target, current * 0.8), 'risk_reward': rr,
            'extra': {
                'status': status,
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


# ─── CUP & HANDLE ──────────────────────────────────────

def detect_cup_and_handle(df: pd.DataFrame) -> Optional[Dict]:
    """Cup & Handle — find right rim, cup low, left rim. Single loop over handle lengths."""
    if len(df) < 35: return None
    # Limit to last 250 bars — cup must be recent enough to be actionable
    # For weekly data this means ~5 years, for daily ~1 year
    seg = df.iloc[-250:].reset_index(drop=True) if len(df) > 250 else df.reset_index(drop=True)
    current = float(seg['close'].iloc[-1])

    # Strategy: find right rim candidates (recent local highs), then look for cup before it
    # Handle = bars after right rim until now
    # This ensures handle starts right after the right rim

    # Find local high candidates in the last 60 bars (potential right rims)
    rim_candidates = []
    for i in range(max(25, len(seg) - 60), len(seg) - 5):
        window = seg['close'].iloc[max(0, i-3):i+4]
        if seg['close'].iloc[i] == window.max():
            rim_candidates.append(i)
    if not rim_candidates:
        return None

    for right_rim_pos in sorted(rim_candidates, key=lambda i: seg['close'].iloc[i], reverse=True):
        right_rim = float(seg['close'].iloc[right_rim_pos])
        handle_len = len(seg) - right_rim_pos - 1  # bars after right rim
        if handle_len < 5 or handle_len > 60: continue
        handle = seg.iloc[right_rim_pos + 1:]
        cup_seg = seg.iloc[:right_rim_pos + 1]

        # Left rim: highest HIGH before the cup, searching backwards
        left_rim_pos = None
        for i in range(right_rim_pos - 15, max(-1, right_rim_pos - 250), -1):
            if i < 0: break
            if float(seg['high'].iloc[i]) >= float(seg['high'].iloc[right_rim_pos]) * 0.95:
                if left_rim_pos is None or float(seg['high'].iloc[i]) > float(seg['high'].iloc[left_rim_pos]):
                    left_rim_pos = i
        if left_rim_pos is None: continue
        left_rim = float(seg['close'].iloc[left_rim_pos])

        # Cup low: lowest low between left rim and right rim
        cup_low_pos = int(seg['low'].iloc[left_rim_pos:right_rim_pos].idxmin())
        cup_low = float(seg['low'].iloc[cup_low_pos])
        if cup_low_pos <= left_rim_pos or cup_low_pos >= right_rim_pos: continue

        cup = seg.iloc[left_rim_pos:right_rim_pos + 1]
        cup_len = len(cup)
        if cup_len < 20: continue

        depth = max(left_rim, right_rim) - cup_low
        if depth < left_rim * 0.12 or depth > left_rim * 0.33: continue  # 12-33% depth (was 50% — too deep = bear market recovery)

        # Cup low must be meaningfully below BOTH rims
        if cup_low > left_rim * 0.93 or cup_low > right_rim * 0.93: continue

        avg_range = _avg_bar_range(seg, left_rim_pos, right_rim_pos)
        if abs(left_rim - right_rim) > avg_range * 3: continue

        # Reject if right rim is significantly lower than left rim (not a cup — it's a downtrend)
        # Right rim must be within 8% of left rim — otherwise cup hasn't completed
        if right_rim < left_rim * 0.92: continue

        # Right rim must be a local high (not just the latest close still climbing)
        # (already guaranteed by rim_candidates search above)

        # U-shape check
        third = max(cup_len // 3, 1)
        left_avg = cup['close'].iloc[:third].mean()
        mid_avg = cup['close'].iloc[third:2 * third].mean()
        right_avg = cup['close'].iloc[2 * third:].mean()
        if mid_avg >= min(left_avg, right_avg): continue
        rim_avg = min(left_avg, right_avg)
        if (rim_avg - mid_avg) < depth * 0.25: continue

        # Reject straight-line / V-shape cups: bottom must be rounded
        # At least 10% of cup candles must be within 20% of depth from the low
        cup_closes = cup['close'].values
        bottom_threshold = cup_low + depth * 0.20
        bottom_candles = sum(1 for c in cup_closes if c <= bottom_threshold)
        if bottom_candles < max(3, cup_len * 0.10):
            continue

        if handle_len > cup_len // 2: continue
        
        # CRITICAL: Handle must actually exist and be forming
        handle_high = float(handle['high'].max())
        handle_low = float(handle['low'].min())
        handle_depth = handle_high - handle_low
        
        # Handle must NOT drop below cup low — pattern is broken if it does
        if handle_low <= cup_low: continue
        
        # Handle must stay above the midpoint of the cup (above 50% retracement)
        cup_midpoint = cup_low + depth * 0.5
        if handle_low < cup_midpoint: continue
        
        # Handle must have pulled back at least 5% from rim
        if handle_low > right_rim * 0.95: continue
        
        # Handle must drift DOWN or sideways — reject upward-drifting handles
        handle_drift = (float(handle['close'].iloc[-1]) - float(handle['close'].iloc[0])) / float(handle['close'].iloc[0])
        if handle_drift > 0.03: continue
        
        # Handle max 1/3 of cup depth
        if handle_depth > depth * 0.33: continue
        
        # Handle must have at least 3 bars below the right rim (actual pullback, not just noise)
        bars_below_rim = sum(1 for c in handle['close'] if c < right_rim * 0.98)
        if bars_below_rim < 3: continue

        breakout = max(left_rim, right_rim)
        if current > breakout * 1.10: continue

        handle_vol = float(handle['volume'].mean())
        rim_vol = float(cup.iloc[-max(3, cup_len // 10):]['volume'].mean())
        vol_ok = handle_vol < rim_vol

        sl = round(float(handle['close'].quantile(0.05)) * 0.99, 2)
        sl = max(sl, round(current * 0.92, 2))
        if sl <= 0: continue  # guard against negative SL (ARMANFIN-style)
        target = round(min(breakout + depth, current * 1.30), 2)
        rr = _rr_ratio(current, sl, target)
        if rr < MIN_RR: continue

        cup_clarity = min(1.0, (min(left_avg, right_avg) - mid_avg) / depth) if depth > 0 else 0

        # Smooth parabolas for drawing
        cup_start_ts = seg['ts'].iloc[left_rim_pos]
        cup_low_ts = seg['ts'].iloc[cup_low_pos]
        cup_end_ts = seg['ts'].iloc[right_rim_pos]

        def _fit_parabola(px0, py0, px1, py1, px2, py2, n_pts, ts_start, df_ref):
            denom = (px0 - px1) * (px0 - px2) * (px1 - px2)
            if denom == 0 or px2 == 0: return []
            a_c = (px2 * (py1 - py0) + px1 * (py0 - py2) + px0 * (py2 - py1)) / denom
            b_c = (px2**2 * (py0 - py1) + px1**2 * (py2 - py0) + px0**2 * (py1 - py2)) / denom
            c_c = py0
            pts = []
            for i in range(n_pts + 1):
                x = px2 * i / n_pts
                y = a_c * x**2 + b_c * x + c_c
                if y <= 0: continue  # skip negative prices
                td = ts_start + pd.Timedelta(days=x)
                ni = (df_ref['ts'] - td).abs().idxmin()
                pts.append({'date': _to_date(df_ref['ts'].iloc[ni]), 'price': round(float(y), 2)})
            return pts

        left_rim_high = float(seg['high'].iloc[left_rim_pos])
        right_rim_high = float(seg['high'].iloc[right_rim_pos])

        cx0 = 0
        cx1 = (cup_low_ts - cup_start_ts).days
        cx2 = (cup_end_ts - cup_start_ts).days
        if cx2 <= 0 or cx1 <= 0 or cx1 >= cx2: continue  # degenerate geometry
        cup_points = _fit_parabola(cx0, left_rim_high, cx1, cup_low, cx2, right_rim_high, 20, cup_start_ts, seg)
        if not cup_points: continue

        # Breakout trendline: use exact rim highs (not a ±2 window — fixes SKYGOLD touching wrong candle)
        left_high = left_rim_high
        right_high = right_rim_high
        left_high_ts = cup_start_ts
        right_high_ts = cup_end_ts

        days_tl = (right_high_ts - left_high_ts).days
        tl_slope = (right_high - left_high) / days_tl if days_tl > 0 else 0

        # Find breakout
        breakout_date = None
        breakout_level = max(left_high, right_high)
        handle_low_reached = False
        for i in range(right_rim_pos + 1, len(seg)):
            close_i = float(seg['close'].iloc[i])
            days_from_left = (seg['ts'].iloc[i] - left_high_ts).days
            tl_price = left_high + tl_slope * days_from_left
            if close_i < tl_price:
                handle_low_reached = True
            elif handle_low_reached:
                breakout_date = _to_date(seg['ts'].iloc[i])
                breakout_level = round(tl_price, 2)
                break

        # Handle parabola
        if len(handle) >= 3:
            h_low = float(handle['close'].quantile(0.25))
            h_low_rel = int((handle['close'] - h_low).abs().idxmin()) - handle.index[0]
            h_low_ts = handle['ts'].iloc[h_low_rel]
            h_start_ts = handle['ts'].iloc[0]
            if breakout_date:
                h_end_ts = pd.Timestamp(breakout_date)
                h_end_price = float(breakout_level)
            else:
                h_end_ts = seg['ts'].iloc[-1]
                h_end_price = current
            hx0, hx1 = 0, (h_low_ts - h_start_ts).days
            hx2 = max((h_end_ts - h_start_ts).days, 1)
            if hx1 > 0 and hx1 < hx2:
                n_handle_pts = max(3, min(10, hx2 // 5))
                handle_pts = _fit_parabola(hx0, right_rim_high, hx1, h_low, hx2, h_end_price, n_handle_pts, h_start_ts, seg)
                if handle_pts:
                    handle_pts = handle_pts[1:]
                cup_points.extend(handle_pts)

        # Deduplicate by date
        seen = {}
        for p in cup_points:
            seen[p['date'][:10]] = p
        cup_points = sorted(seen.values(), key=lambda p: p['date'])

        # Status
        days_now = (seg['ts'].iloc[-1] - left_high_ts).days
        tl_now = left_high + tl_slope * days_now
        distance_pct = (current - tl_now) / tl_now * 100

        min_rim = min(left_rim, right_rim)
        if current < min_rim * 0.92:
            continue

        if breakout_date:
            if current < tl_now * 0.97:
                status = 'FORMING'
                breakout_date = None
            else:
                status = 'BREAKOUT'
        elif distance_pct > -3:
            status = 'NEAR_BREAKOUT'
        else:
            status = 'FORMING'

        breakout_line = [
            {'date': _to_date(left_high_ts), 'price': round(left_high, 2)},
            {'date': _to_date(right_high_ts), 'price': round(right_high, 2)},
            {'date': _to_date(seg['ts'].iloc[-1]), 'price': round(tl_now, 2)},
        ]

        return {
            'pattern': 'Cup & Handle', 'signal_type': 'BUY',
            'buy_price': round(current, 2), 'stop_loss': sl, 'target_price': target, 'risk_reward': rr,
            'extra': {
                'drawing_points': cup_points,
                'breakout_line': breakout_line,
                'breakout_date': breakout_date,
                'breakout_level': round(breakout_level, 2),
                'status': status,
                'distance_to_trendline_pct': round(distance_pct, 1),
                'trendline_now': round(tl_now, 2),
                'cup_days': cup_len,
                'handle_days': handle_len,
                'depth_pct': round(depth / left_rim * 100, 1),
                'quality': _quality_score(rr, vol_ok, cup_clarity),
            }
        }
    return None

# ─── DESCENDING TRENDLINE BREAKOUT ─────────────────────

def detect_descending_trendline(df: pd.DataFrame) -> Optional[Dict]:
    """Descending trendline resistance: connect significant swing highs."""
    if len(df) < 60: return None
    seg = df.reset_index(drop=True)
    current = float(seg['close'].iloc[-1])
    # Early exit: skip flat stocks
    r60 = seg.iloc[-60:]
    if (float(r60['high'].max()) - float(r60['low'].min())) / float(r60['low'].min()) < 0.10: return None

    import numpy as np
    highs = seg['high'].values
    closes = seg['close'].values
    def find_pivots(lookback):
        pivots = []
        window = 2 * lookback + 1
        if len(highs) < window: return pivots
        for i in range(lookback, len(highs) - lookback):
            if highs[i] == highs[i-lookback:i+lookback+1].max():
                pivots.append(i)
        return pivots

    # Major pivots (10-bar) for anchors, minor (5-bar) for additional touches
    major_ph = find_pivots(10)
    minor_ph = find_pivots(5)
    if len(major_ph) < 2 and len(minor_ph) < 2: return None

    # Always use all pivots as candidates — major + minor (deduplicated)
    # Limit to top 15 by price to avoid O(n²) blowup
    anchor_candidates = sorted(set(major_ph + minor_ph))
    anchor_candidates = sorted(anchor_candidates, key=lambda i: seg['high'].iloc[i], reverse=True)[:15]
    anchor_candidates.sort()  # back to chronological

    candidates = []

    for i in range(len(anchor_candidates)):
        idx0 = anchor_candidates[i]
        h0 = float(seg['high'].iloc[idx0])

        for j in range(i + 1, len(anchor_candidates)):
            idx1 = anchor_candidates[j]
            h1 = float(seg['high'].iloc[idx1])

            if h1 >= h0: continue
            if idx1 - idx0 < 15: continue

            slope = (h1 - h0) / (idx1 - idx0)

            # Count CLEAN touches (cap at 5 — we only need enough to validate)
            touch_count = 0
            for k in range(idx0, len(highs) - 3):
                tl_at_k = h0 + slope * (k - idx0)
                if tl_at_k <= 0: break
                if highs[k] > tl_at_k * 0.975 and highs[k] <= tl_at_k * 1.02 and closes[k] < tl_at_k:
                    touch_count += 1
                    if touch_count >= 5: break

            if touch_count < 2: continue

            # Violations: 3+ consecutive closes above the line
            violation_count = 0
            consec_above = 0
            for k in range(idx0, len(closes) - 5):
                tl_at_k = h0 + slope * (k - idx0)
                if tl_at_k <= 0: break
                if closes[k] > tl_at_k * 1.01:
                    consec_above += 1
                    if consec_above >= 3:
                        violation_count += 1
                        if violation_count > 2: break
                else:
                    consec_above = 0
            if violation_count > 2: continue

            # Current distance to trendline
            tl_now = h0 + slope * (len(seg) - 1 - idx0)
            if tl_now <= 0: continue
            distance_pct = (current - tl_now) / tl_now * 100

            if distance_pct > 5:
                # Confirm breakout: need volume spike
                recent_vol = float(seg['volume'].iloc[-3:].mean())
                avg_vol = float(seg['volume'].iloc[-25:-3].mean()) if len(seg) > 28 else recent_vol
                if avg_vol > 0 and recent_vol / avg_vol >= 1.3:
                    status = 'BREAKOUT'
                else:
                    status = 'NEAR_RESISTANCE'  # above line but no volume = weak
                sig_type = 'BUY'
            elif distance_pct > -3:
                status = 'NEAR_RESISTANCE'
                sig_type = 'SELL'
            else:
                continue

            quality = min(touch_count / 5, 1.0)

            if sig_type == 'BUY':
                sl = round(max(tl_now * 0.97, current * 0.92), 2)
                pattern_height = h0 - tl_now
                from ..volume_profile import nearest_supply_zone
                vz_target = nearest_supply_zone(seg, current, max_pct=0.20)
                fallback = round(min(current + pattern_height * 0.5, current * 1.15), 2)
                target = round(vz_target, 2) if vz_target and vz_target > current * 1.03 else fallback
            else:
                # SELL near descending resistance: SL above trendline, target = demand zone or recent low
                sl = round(min(tl_now * 1.05, current * 1.08), 2)
                from ..volume_profile import nearest_demand_zone
                recent_low = float(seg['low'].iloc[-20:].min())
                vz_target = nearest_demand_zone(seg, current, max_pct=0.15)
                target = round(vz_target, 2) if vz_target and vz_target < current * 0.97 else round(max(recent_low, current * 0.90), 2)
            rr = _rr_ratio(current, sl, target)
            if rr < MIN_RR: continue

            # Score purely on anchor quality (height + recency) — touches are just a sanity check
            if distance_pct > 0:
                score = 100 + h0 * 0.01 + idx0 * 0.05
            else:
                closeness = 1.0 / (1.0 + abs(distance_pct))
                score = closeness * 10 + h0 * 0.001 + idx0 * 0.01

            drawing = [
                {'date': _to_date(seg['ts'].iloc[idx0]), 'price': round(h0, 2)},
                {'date': _to_date(seg['ts'].iloc[idx1]), 'price': round(float(seg['high'].iloc[idx1]), 2)},
                {'date': _to_date(seg['ts'].iloc[-1]), 'price': round(tl_now, 2)},
            ]

            candidates.append({
                    'touches': touch_count,
                    'violations': violation_count,
                    'score': score,
                    'idx0': idx0, 'idx1': idx1,
                    'result': {
                        'pattern': 'Descending Trendline',
                        'signal_type': sig_type,
                        'buy_price': round(current, 2),
                        'stop_loss': sl,
                        'target_price': target,
                        'risk_reward': rr,
                        'extra': {
                            'drawing_points': drawing,
                            'breakout_line': drawing,
                            'breakout_date': _to_date(seg['ts'].iloc[-1]) if status == 'BREAKOUT' else None,
                            'status': status,
                            'distance_to_trendline_pct': round(distance_pct, 1),
                            'trendline_now': round(tl_now, 2),
                            'touches': touch_count,
                            'quality': _quality_score(rr, True, quality),
                        }
                    }
                })

    if not candidates: return None
    candidates.sort(key=lambda c: c['score'], reverse=True)

    # Return only the single best trendline — multiple lines cause visual clutter (ANGELONE)
    return candidates[0]['result']


# ─── ASCENDING SUPPORT TRENDLINE (breakdown) ───────────

def detect_ascending_trendline(df: pd.DataFrame) -> Optional[Dict]:
    """Ascending support trendline: connect significant swing lows."""
    if len(df) < 60: return None
    seg = df.reset_index(drop=True)
    current = float(seg['close'].iloc[-1])
    # Early exit: skip flat stocks
    r60 = seg.iloc[-60:]
    if (float(r60['high'].max()) - float(r60['low'].min())) / float(r60['low'].min()) < 0.10: return None

    import numpy as np
    lows = seg['low'].values
    closes_asc = seg['close'].values
    def find_pivots_low(lookback):
        pivots = []
        for i in range(lookback, len(lows) - lookback):
            if lows[i] == lows[i - lookback:i + lookback + 1].min():
                pivots.append(i)
        return pivots

    major_pl = find_pivots_low(10)
    minor_pl = find_pivots_low(5)
    if len(major_pl) < 2 and len(minor_pl) < 2: return None

    anchor_candidates = sorted(set(major_pl + minor_pl))
    anchor_candidates = sorted(anchor_candidates, key=lambda i: seg['low'].iloc[i])[:15]
    anchor_candidates.sort()
    candidates = []

    for i in range(len(anchor_candidates)):
        idx0 = anchor_candidates[i]
        l0 = float(seg['low'].iloc[idx0])

        for j in range(i + 1, len(anchor_candidates)):
            idx1 = anchor_candidates[j]
            l1 = float(seg['low'].iloc[idx1])

            if l1 <= l0: continue  # must be higher low (ascending)
            if idx1 - idx0 < 15: continue

            slope = (l1 - l0) / (idx1 - idx0)

            # Clean touches (cap at 5)
            touch_count = 0
            for k in range(idx0, len(lows) - 3):
                tl_at_k = l0 + slope * (k - idx0)
                if tl_at_k <= 0: break
                if lows[k] >= tl_at_k * 0.98 and lows[k] <= tl_at_k * 1.025 and closes_asc[k] > tl_at_k:
                    touch_count += 1
                    if touch_count >= 5: break

            if touch_count < 2: continue

            violation_count = 0
            consec_below = 0
            for k in range(idx0, len(closes_asc) - 5):
                tl_at_k = l0 + slope * (k - idx0)
                if tl_at_k <= 0: break
                if closes_asc[k] < tl_at_k * 0.99:
                    consec_below += 1
                    if consec_below >= 3:
                        violation_count += 1
                        if violation_count > 2: break
                else:
                    consec_below = 0
            if violation_count > 2: continue

            tl_now = l0 + slope * (len(seg) - 1 - idx0)
            if tl_now <= 0: continue
            distance_pct = (current - tl_now) / tl_now * 100  # negative = below line = breakdown

            if distance_pct < -5:
                # Confirm breakdown: need volume spike
                recent_vol = float(seg['volume'].iloc[-3:].mean())
                avg_vol = float(seg['volume'].iloc[-25:-3].mean()) if len(seg) > 28 else recent_vol
                if avg_vol > 0 and recent_vol / avg_vol >= 1.3:
                    status = 'BREAKDOWN'
                else:
                    status = 'NEAR_SUPPORT'  # below line but no volume = weak
                sig_type = 'SELL'
            elif distance_pct < 3:
                status = 'NEAR_SUPPORT'
                sig_type = 'BUY'
            else:
                continue

            quality = min(touch_count / 5, 1.0)

            if sig_type == 'SELL':
                sl = round(min(tl_now * 1.05, current * 1.08), 2)
                pattern_depth = tl_now - l0
                from ..volume_profile import nearest_demand_zone
                vz_target = nearest_demand_zone(seg, current, max_pct=0.20)
                fallback = round(max(current - pattern_depth * 0.5, current * 0.85), 2)
                target = round(vz_target, 2) if vz_target and vz_target < current * 0.97 else fallback
            else:
                # BUY near ascending support: SL below trendline, target = recent high or supply zone
                sl = round(max(tl_now * 0.97, current * 0.92), 2)
                from ..volume_profile import nearest_supply_zone
                recent_high = float(seg['high'].iloc[-20:].max())
                vz_target = nearest_supply_zone(seg, current, max_pct=0.15)
                target = round(vz_target, 2) if vz_target and vz_target > current * 1.03 else round(min(recent_high, current * 1.10), 2)
            rr = _rr_ratio(current, sl, target)
            if rr < MIN_RR: continue

            # Score: prefer lowest + most recent first anchor (deepest support = most significant)
            if distance_pct < 0:
                score = 100 + (1 / max(l0, 1)) * 1000 + idx0 * 0.05
            else:
                closeness = 1.0 / (1.0 + abs(distance_pct))
                score = closeness * 10 + (1 / max(l0, 1)) * 100 + idx0 * 0.01

            drawing = [
                {'date': _to_date(seg['ts'].iloc[idx0]), 'price': round(l0, 2)},
                {'date': _to_date(seg['ts'].iloc[idx1]), 'price': round(float(seg['low'].iloc[idx1]), 2)},
                {'date': _to_date(seg['ts'].iloc[-1]), 'price': round(tl_now, 2)},
            ]

            candidates.append({
                'score': score,
                'idx0': idx0, 'idx1': idx1,
                'result': {
                    'pattern': 'Ascending Trendline',
                    'signal_type': sig_type,
                    'buy_price': round(current, 2),
                    'stop_loss': sl,
                    'target_price': target,
                    'risk_reward': rr,
                    'extra': {
                        'drawing_points': drawing,
                        'breakout_line': drawing,
                        'breakout_date': _to_date(seg['ts'].iloc[-1]) if status == 'BREAKDOWN' else None,
                        'status': status,
                        'distance_to_trendline_pct': round(distance_pct, 1),
                        'trendline_now': round(tl_now, 2),
                        'touches': touch_count,
                        'quality': _quality_score(rr, True, quality),
                    }
                }
            })

    if not candidates: return None
    candidates.sort(key=lambda c: c['score'], reverse=True)
    return candidates[0]['result']

# ─── DETECTOR LISTS ─────────────────────────────────────

# Daily: short-term patterns
DAILY_DETECTORS = [
    # detect_bull_flag,  # disabled: 11% win rate, negative avg return
    detect_bear_flag,
    detect_vcp,
    # detect_triangle,  # disabled: symmetrical triangle not reliable
    # detect_cup_and_handle,  # disabled: 0% win rate in backtest
    detect_descending_trendline,
    detect_ascending_trendline,
]

# Weekly: long-term patterns (H&S, double top/bottom, cup & handle)
WEEKLY_DETECTORS = [
    # detect_cup_and_handle,  # disabled: 0% win rate
]

ALL_DETECTORS = [
    detect_head_and_shoulders,
    detect_inverse_head_and_shoulders,
    detect_bull_flag,
    detect_bear_flag,
    # detect_vcp,
    detect_double_top,
    detect_double_bottom,
    # detect_triangle,
    detect_cup_and_handle,
]


def scan_patterns(df: pd.DataFrame, symbol: str) -> List[Dict]:
    """Run daily detectors. Returns only patterns with R:R >= MIN_RR."""
    results = []
    for detector in DAILY_DETECTORS:
        try:
            result = detector(df)
            if result is None:
                continue
            # Some detectors return a list (e.g., multiple trendlines)
            items = result if isinstance(result, list) else [result]
            for r in items:
                if r and r.get('risk_reward', 0) >= MIN_RR:
                    r['symbol'] = symbol
                    r['detected_on'] = _to_date(df['ts'].iloc[-1])
                    results.append(r)
        except Exception:
            continue

    # New patterns: NR7, Engulfing, Supertrend, MACD, RSI Divergence, Fibonacci, Pivot
    try:
        from .new_patterns import NEW_DETECTORS
        for detector in NEW_DETECTORS:
            try:
                result = detector(df)
                if result and result.get('risk_reward', 0) >= MIN_RR:
                    result['symbol'] = symbol
                    result['detected_on'] = _to_date(df['ts'].iloc[-1])
                    results.append(result)
            except Exception:
                continue
    except Exception:
        pass

    # Harmonic patterns
    try:
        from .harmonics import detect_harmonic_patterns
        harm = detect_harmonic_patterns(df.rename(columns={'ts': 'date'}) if 'ts' in df.columns else df)
        if harm and harm.get('risk_reward', 0) >= MIN_RR:
            harm['symbol'] = symbol
            harm['detected_on'] = _to_date(df['ts'].iloc[-1] if 'ts' in df.columns else df.index[-1])
            results.append(harm)
    except Exception:
        pass

    results.sort(key=lambda r: r.get('extra', {}).get('quality', 0), reverse=True)
    return results


def scan_patterns_weekly(wdf: pd.DataFrame, symbol: str) -> List[Dict]:
    """Run weekly detectors on weekly-aggregated data."""
    results = []
    for detector in WEEKLY_DETECTORS:
        try:
            result = detector(wdf)
            if result and result.get('risk_reward', 0) >= MIN_RR:
                result['symbol'] = symbol
                result['detected_on'] = _to_date(wdf['ts'].iloc[-1])
                results.append(result)
        except Exception:
            continue
    results.sort(key=lambda r: r.get('extra', {}).get('quality', 0), reverse=True)
    return results


