"""
Harmonic pattern detector for NSE stocks.

Detects XABCD harmonic patterns using Fibonacci ratios:
- Gartley: XA=0.618, AB=0.382-0.886, BC=0.382-0.886, CD=1.272-1.618
- Bat:     XA=0.382-0.5, AB=0.382-0.886, BC=0.382-0.886, CD=1.618-2.618
- Butterfly: XA=0.786, AB=0.382-0.886, BC=0.382-0.886, CD=1.618-2.618
- Crab:    XA=0.382-0.618, AB=0.382-0.886, BC=0.382-0.886, CD=2.618-3.618
- ABCD:    AB=BC (equal legs), CD=1.272-1.618 of BC

Reference: https://github.com/BennyThadikaran/stock-pattern
"""
from typing import Optional, Dict, List
import pandas as pd
import numpy as np


# Fibonacci tolerance: how close a ratio needs to be to the target
TOLERANCE = 0.10  # 10% tolerance on Fibonacci ratios

# Pattern definitions: (XA_ratio, CD_ratio_min, CD_ratio_max)
# XA_ratio: how far B retraces XA
# CD_ratio: how far D extends BC (PRZ = Potential Reversal Zone)
HARMONIC_PATTERNS = {
    'Gartley': {
        'bull': {'XB': (0.618, 0.618), 'BC': (0.382, 0.886), 'XD': (0.786, 0.786)},
        'bear': {'XB': (0.618, 0.618), 'BC': (0.382, 0.886), 'XD': (0.786, 0.786)},
    },
    'Bat': {
        'bull': {'XB': (0.382, 0.500), 'BC': (0.382, 0.886), 'XD': (0.886, 0.886)},
        'bear': {'XB': (0.382, 0.500), 'BC': (0.382, 0.886), 'XD': (0.886, 0.886)},
    },
    'Butterfly': {
        'bull': {'XB': (0.786, 0.786), 'BC': (0.382, 0.886), 'XD': (1.272, 1.618)},
        'bear': {'XB': (0.786, 0.786), 'BC': (0.382, 0.886), 'XD': (1.272, 1.618)},
    },
    'Crab': {
        'bull': {'XB': (0.382, 0.618), 'BC': (0.382, 0.886), 'XD': (1.618, 1.618)},
        'bear': {'XB': (0.382, 0.618), 'BC': (0.382, 0.886), 'XD': (1.618, 1.618)},
    },
}


def _ratio_ok(actual: float, lo: float, hi: float, tol: float = TOLERANCE) -> bool:
    """Check if actual ratio is within [lo*(1-tol), hi*(1+tol)]"""
    return lo * (1 - tol) <= actual <= hi * (1 + tol)


def _find_pivots(df: pd.DataFrame, lookback: int = 5) -> List[Dict]:
    """Find swing highs and lows using rolling window."""
    highs = df['high'].values
    lows = df['low'].values
    # Handle both string dates and timestamps
    if 'date' in df.columns:
        raw_dates = df['date'].values
    elif 'ts' in df.columns:
        raw_dates = df['ts'].values
    else:
        raw_dates = df.index.astype(str).values

    dates = [str(d)[:10] for d in raw_dates]  # normalize to YYYY-MM-DD

    pivots = []
    for i in range(lookback, len(df) - lookback):
        # Swing high
        if highs[i] == max(highs[i - lookback:i + lookback + 1]):
            pivots.append({'idx': i, 'price': float(highs[i]), 'date': dates[i], 'type': 'H'})
        # Swing low
        elif lows[i] == min(lows[i - lookback:i + lookback + 1]):
            pivots.append({'idx': i, 'price': float(lows[i]), 'date': dates[i], 'type': 'L'})

    # Deduplicate consecutive same-type pivots, keep the more extreme one
    deduped = []
    for p in pivots:
        if deduped and deduped[-1]['type'] == p['type']:
            if p['type'] == 'H' and p['price'] > deduped[-1]['price']:
                deduped[-1] = p
            elif p['type'] == 'L' and p['price'] < deduped[-1]['price']:
                deduped[-1] = p
        else:
            deduped.append(p)

    return deduped


def detect_harmonic_patterns(df: pd.DataFrame) -> Optional[Dict]:
    """
    Detect harmonic XABCD patterns in the last 120 bars.
    D is the current price (PRZ = Potential Reversal Zone).
    Returns the best pattern found, or None.
    """
    if len(df) < 50:
        return None

    seg = df.iloc[-120:].reset_index(drop=True)
    pivots = _find_pivots(seg, lookback=5)

    if len(pivots) < 4:
        return None

    current_price = float(seg['close'].iloc[-1])
    current_date = str(seg['ts'].iloc[-1] if 'ts' in seg.columns else seg['date'].iloc[-1])[:10]
    best = None
    best_score = 0.0

    # Try all combinations of 4 confirmed pivots as X, A, B, C
    # D = current price (PRZ completion)
    for i in range(len(pivots) - 3):
        X, A, B, C = pivots[i], pivots[i+1], pivots[i+2], pivots[i+3]

        # C must be recent (last 30 bars)
        if C['idx'] < len(seg) - 30:
            continue

        xp, ap, bp, cp = X['price'], A['price'], B['price'], C['price']
        dp = current_price

        # Determine direction from X-A leg
        is_bull = X['type'] == 'H' and A['type'] == 'L'  # X high, A low → bullish
        is_bear = X['type'] == 'L' and A['type'] == 'H'  # X low, A high → bearish

        if not is_bull and not is_bear:
            continue

        # Validate B and C alternate correctly
        if is_bull and not (B['type'] == 'H' and C['type'] == 'L'):
            continue
        if is_bear and not (B['type'] == 'L' and C['type'] == 'H'):
            continue

        # XA leg
        xa = abs(ap - xp)
        if xa < xp * 0.03:  # minimum 3% move
            continue

        # AB retracement of XA
        ab = abs(bp - ap)
        xb_ratio = ab / xa if xa > 0 else 0

        # BC retracement of AB
        bc = abs(cp - bp)
        bc_ratio = bc / ab if ab > 0 else 0

        # XD ratio: how far D is from X relative to XA
        xd = abs(dp - xp)
        xd_ratio = xd / xa if xa > 0 else 0

        direction = 'bull' if is_bull else 'bear'

        for pattern_name, specs in HARMONIC_PATTERNS.items():
            spec = specs[direction]
            xb_lo, xb_hi = spec['XB']
            bc_lo, bc_hi = spec['BC']
            xd_lo, xd_hi = spec['XD']

            if not _ratio_ok(xb_ratio, xb_lo, xb_hi):
                continue
            if not _ratio_ok(bc_ratio, bc_lo, bc_hi):
                continue
            if not _ratio_ok(xd_ratio, xd_lo, xd_hi):
                continue

            # Score: how close current price is to the ideal D (PRZ)
            # Ideal D = X + XA * xd_target
            xd_target = (xd_lo + xd_hi) / 2
            ideal_d = xp + xa * xd_target * (1 if is_bear else -1)
            prz_distance = abs(current_price - ideal_d) / ideal_d
            score = max(0, 1.0 - prz_distance * 5)  # penalize distance from PRZ

            if score > best_score:
                best_score = score
                # Target: retracement back to C level (0.618 of CD)
                target = cp
                # SL: beyond D by 2%
                sl = dp * (0.98 if is_bull else 1.02)
                risk = abs(current_price - sl)
                reward = abs(target - current_price)
                rr = round(reward / risk, 1) if risk > 0 else 0

                if rr < 1.5:
                    continue

                best = {
                    'pattern': f'{pattern_name} ({direction.title()})',
                    'signal_type': 'BUY' if is_bull else 'SELL',
                    'status': 'FORMING',
                    'buy_price': round(current_price, 2),
                    'stop_loss': round(sl, 2),
                    'target_price': round(target, 2),
                    'risk_reward': rr,
                    'confidence': round(min(score, 0.90), 2),
                    'drawing': {
                        'type': 'harmonic',
                        'status': 'FORMING',
                        'points': [
                            {'label': 'X', 'date': X['date'], 'price': xp},
                            {'label': 'A', 'date': A['date'], 'price': ap},
                            {'label': 'B', 'date': B['date'], 'price': bp},
                            {'label': 'C', 'date': C['date'], 'price': cp},
                            {'label': 'D', 'date': current_date, 'price': dp},
                        ],
                        'xb_ratio': round(xb_ratio, 3),
                        'bc_ratio': round(bc_ratio, 3),
                        'xd_ratio': round(xd_ratio, 3),
                    }
                }

    return best
