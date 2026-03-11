"""Additional pattern detectors: NR7, Engulfing, Supertrend, MACD Crossover,
RSI Divergence, Fibonacci Retracement, Pivot Breakout, VCP (re-enabled).

All return the same signal dict format as chart_patterns.py.
"""
import numpy as np
import pandas as pd
from typing import Optional, Dict, List
import os

MIN_RR = float(os.environ.get('MIN_RISK_REWARD', '2.0'))


def _to_date(ts) -> str:
    if isinstance(ts, str): return ts[:10]
    return pd.Timestamp(ts).strftime('%Y-%m-%d')


def _ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def _rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(com=period - 1, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(com=period - 1, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


# ── 1. NR7 — Narrowest Range in 7 days ───────────────────────────────────────

def detect_nr7(df: pd.DataFrame) -> Optional[Dict]:
    """NR7: today's high-low range is the narrowest of the last 7 days.
    Signals volatility compression before expansion. Popular in Indian swing trading.
    """
    if len(df) < 10:
        return None

    ranges = df['high'] - df['low']
    today_range = float(ranges.iloc[-1])
    min_7 = float(ranges.iloc[-7:].min())

    if today_range != min_7:
        return None

    # Must be in uptrend (above 20 EMA)
    ema20 = float(_ema(df['close'], 20).iloc[-1])
    current = float(df['close'].iloc[-1])
    if current < ema20:
        return None

    # Entry: breakout above today's high
    entry = float(df['high'].iloc[-1])
    sl = float(df['low'].iloc[-7:].min())
    risk = entry - sl
    if risk <= 0:
        return None
    target = round(entry + risk * 2, 2)
    rr = round((target - entry) / risk, 1)
    if rr < MIN_RR:
        return None

    return {
        'pattern': 'NR7',
        'signal_type': 'BUY',
        'buy_price': round(entry, 2),
        'stop_loss': round(sl, 2),
        'target_price': target,
        'risk_reward': rr,
        'extra': {
            'status': 'NEAR_BREAKOUT',
            'quality': 0.6,
            'nr7_range': round(today_range, 2),
            'drawing_points': None,
        },
    }


# ── 2. Bullish / Bearish Engulfing ────────────────────────────────────────────

def detect_engulfing(df: pd.DataFrame) -> Optional[Dict]:
    """Bullish or bearish engulfing candle at key level."""
    if len(df) < 20:
        return None

    prev_open  = float(df['open'].iloc[-2])
    prev_close = float(df['close'].iloc[-2])
    curr_open  = float(df['open'].iloc[-1])
    curr_close = float(df['close'].iloc[-1])
    curr_vol   = float(df['volume'].iloc[-1])
    avg_vol    = float(df['volume'].iloc[-20:].mean())

    prev_bearish = prev_close < prev_open
    curr_bullish = curr_close > curr_open

    # Bullish engulfing: previous red candle fully engulfed by green candle
    if (prev_bearish and curr_bullish
            and curr_open <= prev_close
            and curr_close >= prev_open
            and curr_vol > avg_vol * 1.2):

        # Must be near support (within 3% of 20-day low)
        low_20 = float(df['low'].iloc[-20:].min())
        if curr_close > low_20 * 1.05:
            return None

        entry = curr_close
        sl = float(df['low'].iloc[-1])
        risk = entry - sl
        if risk <= 0:
            return None
        target = round(entry + risk * 2, 2)
        rr = round((target - entry) / risk, 1)
        if rr < MIN_RR:
            return None

        return {
            'pattern': 'Bullish Engulfing',
            'signal_type': 'BUY',
            'buy_price': round(entry, 2),
            'stop_loss': round(sl, 2),
            'target_price': target,
            'risk_reward': rr,
            'extra': {'status': 'BREAKOUT', 'quality': 0.65, 'drawing_points': None},
        }

    prev_bullish = prev_close > prev_open
    curr_bearish = curr_close < curr_open

    # Bearish engulfing: previous green candle fully engulfed by red candle
    if (prev_bullish and curr_bearish
            and curr_open >= prev_close
            and curr_close <= prev_open
            and curr_vol > avg_vol * 1.2):

        # Must be near resistance (within 3% of 20-day high)
        high_20 = float(df['high'].iloc[-20:].max())
        if curr_close < high_20 * 0.95:
            return None

        entry = curr_close
        sl = float(df['high'].iloc[-1])
        risk = sl - entry
        if risk <= 0:
            return None
        target = round(entry - risk * 2, 2)
        rr = round((entry - target) / risk, 1)
        if rr < MIN_RR:
            return None

        return {
            'pattern': 'Bearish Engulfing',
            'signal_type': 'SELL',
            'buy_price': round(entry, 2),
            'stop_loss': round(sl, 2),
            'target_price': target,
            'risk_reward': rr,
            'extra': {'status': 'BREAKDOWN', 'quality': 0.65, 'drawing_points': None},
        }

    return None


# ── 3. Supertrend ─────────────────────────────────────────────────────────────

def detect_supertrend(df: pd.DataFrame, period: int = 10, multiplier: float = 3.0) -> Optional[Dict]:
    """Supertrend crossover — most popular indicator in Indian retail trading."""
    from app.strategy_params import get_params
    p = get_params('Supertrend')
    period = p.get('period', period)
    multiplier = p.get('multiplier', multiplier)
    if len(df) < period + 5:
        return None

    high = df['high'].values.astype(float)
    low  = df['low'].values.astype(float)
    close = df['close'].values.astype(float)

    # ATR
    tr = np.maximum(high[1:] - low[1:],
         np.maximum(abs(high[1:] - close[:-1]),
                    abs(low[1:] - close[:-1])))
    atr = np.full(len(close), np.nan)
    atr[period] = tr[:period].mean()
    for i in range(period + 1, len(close)):
        atr[i] = (atr[i-1] * (period - 1) + tr[i-1]) / period

    # Basic bands
    hl2 = (high + low) / 2
    upper = hl2 + multiplier * atr
    lower = hl2 - multiplier * atr

    # Supertrend
    st = np.full(len(close), np.nan)
    direction = np.zeros(len(close))  # 1=bullish, -1=bearish

    for i in range(period + 1, len(close)):
        if np.isnan(atr[i]):
            continue
        # Upper band
        upper[i] = min(upper[i], upper[i-1]) if close[i-1] <= upper[i-1] else upper[i]
        # Lower band
        lower[i] = max(lower[i], lower[i-1]) if close[i-1] >= lower[i-1] else lower[i]

        if close[i] > upper[i-1]:
            direction[i] = 1
            st[i] = lower[i]
        elif close[i] < lower[i-1]:
            direction[i] = -1
            st[i] = upper[i]
        else:
            direction[i] = direction[i-1]
            st[i] = lower[i] if direction[i] == 1 else upper[i]

    # Detect crossover (direction changed today)
    if len(direction) < 2 or np.isnan(st[-1]):
        return None

    prev_dir = direction[-2]
    curr_dir = direction[-1]

    if prev_dir == -1 and curr_dir == 1:
        # Bullish crossover
        entry = float(close[-1])
        sl = float(st[-1])
        risk = entry - sl
        if risk <= 0:
            return None
        target = round(entry + risk * 2, 2)
        rr = round((target - entry) / risk, 1)
        if rr < MIN_RR:
            return None
        # Add drawing points for the supertrend line (last 20 bars)
        drawing_points = []
        for i in range(max(period + 1, len(st) - 20), len(st)):
            if not np.isnan(st[i]):
                drawing_points.append({
                    'date': _to_date(df['ts'].iloc[i]),
                    'price': float(st[i])
                })
        
        return {
            'pattern': 'Supertrend Crossover',
            'signal_type': 'BUY',
            'buy_price': round(entry, 2),
            'stop_loss': round(sl, 2),
            'target_price': target,
            'risk_reward': rr,
            'extra': {'status': 'BREAKOUT', 'quality': 0.65,
                      'supertrend': round(float(st[-1]), 2), 'drawing_points': drawing_points},
        }

    if prev_dir == 1 and curr_dir == -1:
        # Bearish crossover
        entry = float(close[-1])
        sl = float(st[-1])
        risk = sl - entry
        if risk <= 0:
            return None
        target = round(entry - risk * 2, 2)
        rr = round((entry - target) / risk, 1)
        if rr < MIN_RR:
            return None
        # Add drawing points for the supertrend line (last 20 bars)
        drawing_points = []
        for i in range(max(period + 1, len(st) - 20), len(st)):
            if not np.isnan(st[i]):
                drawing_points.append({
                    'date': _to_date(df['ts'].iloc[i]),
                    'price': float(st[i])
                })
        
        return {
            'pattern': 'Supertrend Crossover',
            'signal_type': 'SELL',
            'buy_price': round(entry, 2),
            'stop_loss': round(sl, 2),
            'target_price': target,
            'risk_reward': rr,
            'extra': {'status': 'BREAKDOWN', 'quality': 0.65,
                      'supertrend': round(float(st[-1]), 2), 'drawing_points': drawing_points},
        }

    return None


# ── 4. MACD Crossover ─────────────────────────────────────────────────────────

def detect_macd_crossover(df: pd.DataFrame) -> Optional[Dict]:
    """MACD line crosses above signal line while histogram turns positive."""
    from app.strategy_params import get_params
    p = get_params('MACD Crossover')
    fast, slow, sig_p = p.get('fast', 12), p.get('slow', 26), p.get('signal', 9)
    if len(df) < slow + sig_p + 5:
        return None

    close = df['close']
    macd_line = _ema(close, fast) - _ema(close, slow)
    signal_line = _ema(macd_line, sig_p)
    hist = macd_line - signal_line

    # Crossover: MACD crossed above signal today
    if not (float(macd_line.iloc[-2]) < float(signal_line.iloc[-2]) and
            float(macd_line.iloc[-1]) > float(signal_line.iloc[-1])):
        return None

    # Must be above zero line (bullish momentum)
    if float(macd_line.iloc[-1]) < 0:
        return None

    # Histogram must be turning positive (momentum building)
    if float(hist.iloc[-1]) <= 0:
        return None

    entry = float(close.iloc[-1])
    # SL: recent swing low
    sl = float(df['low'].iloc[-10:].min())
    risk = entry - sl
    if risk <= 0:
        return None
    target = round(entry + risk * 2, 2)
    rr = round((target - entry) / risk, 1)
    if rr < MIN_RR:
        return None

    return {
        'pattern': 'MACD Crossover',
        'signal_type': 'BUY',
        'buy_price': round(entry, 2),
        'stop_loss': round(sl, 2),
        'target_price': target,
        'risk_reward': rr,
        'extra': {
            'status': 'ENTRY',
            'quality': 0.6,
            'macd': round(float(macd_line.iloc[-1]), 4),
            'signal': round(float(signal_line.iloc[-1]), 4),
            'drawing_points': None,
        },
    }


# ── 5. RSI Divergence ─────────────────────────────────────────────────────────

def detect_rsi_divergence(df: pd.DataFrame) -> Optional[Dict]:
    """Bullish divergence: price makes lower low but RSI makes higher low."""
    from app.strategy_params import get_params
    p = get_params('RSI Divergence')
    rsi_period = p.get('period', 14)
    oversold    = p.get('oversold', 40)
    div_min     = p.get('diverge_min', 3)
    if len(df) < 30:
        return None

    close = df['close']
    rsi = _rsi(close, rsi_period)

    # Find two recent lows in price (last 30 bars)
    lows = df['low'].iloc[-30:].values
    rsi_vals = rsi.iloc[-30:].values

    idx1 = int(np.argmin(lows[:-5]))
    idx2 = int(np.argmin(lows[idx1+3:]) + idx1 + 3)

    if idx2 >= len(lows) or idx1 >= idx2:
        return None

    price_low1, price_low2 = lows[idx1], lows[idx2]
    rsi_low1,   rsi_low2   = rsi_vals[idx1], rsi_vals[idx2]

    if not (price_low2 < price_low1 * 0.99 and rsi_low2 > rsi_low1 + div_min):
        return None

    if rsi_low2 > oversold:
        return None

    # Current price must be recovering (above second low)
    current = float(close.iloc[-1])
    if current < price_low2 * 1.01:
        return None

    entry = current
    sl = float(price_low2) * 0.99
    risk = entry - sl
    if risk <= 0:
        return None
    target = round(entry + risk * 2, 2)
    rr = round((target - entry) / risk, 1)
    if rr < MIN_RR:
        return None

    return {
        'pattern': 'RSI Divergence',
        'signal_type': 'BUY',
        'buy_price': round(entry, 2),
        'stop_loss': round(sl, 2),
        'target_price': target,
        'risk_reward': rr,
        'extra': {
            'status': 'ENTRY',
            'quality': 0.7,
            'rsi': round(float(rsi.iloc[-1]), 1),
            'drawing_points': None,
        },
    }


# ── 6. Fibonacci Retracement ──────────────────────────────────────────────────

def detect_fibonacci_retracement(df: pd.DataFrame) -> Optional[Dict]:
    """Price pulls back to 38.2%, 50%, or 61.8% Fibonacci level then bounces."""
    if len(df) < 40:
        return None

    # Find the most recent significant swing high and low
    highs = df['high'].values.astype(float)
    lows  = df['low'].values.astype(float)
    close = df['close'].values.astype(float)

    # Look for uptrend: swing low then swing high in last 40 bars
    swing_low_idx  = int(np.argmin(lows[-40:-10])) + len(lows) - 40
    swing_high_idx = int(np.argmax(highs[swing_low_idx:-5])) + swing_low_idx

    if swing_high_idx <= swing_low_idx:
        return None

    swing_low  = lows[swing_low_idx]
    swing_high = highs[swing_high_idx]
    move = swing_high - swing_low

    if move < swing_low * 0.05:  # need at least 5% move
        return None

    # Fibonacci levels
    fib_382 = swing_high - move * 0.382
    fib_500 = swing_high - move * 0.500
    fib_618 = swing_high - move * 0.618

    current = float(close[-1])
    prev    = float(close[-2])

    # Check if price is bouncing off a fib level (within 1%)
    for fib_level, fib_name in [(fib_382, '38.2%'), (fib_500, '50%'), (fib_618, '61.8%')]:
        if (abs(current - fib_level) / fib_level < 0.01 and current > prev):
            entry = current
            sl = round(fib_level * 0.98, 2)
            risk = entry - sl
            if risk <= 0:
                continue
            target = round(entry + risk * 2, 2)
            rr = round((target - entry) / risk, 1)
            if rr < MIN_RR:
                continue

            return {
                'pattern': f'Fibonacci {fib_name} Bounce',
                'signal_type': 'BUY',
                'buy_price': round(entry, 2),
                'stop_loss': sl,
                'target_price': target,
                'risk_reward': rr,
                'extra': {
                    'status': 'ENTRY',
                    'quality': 0.65,
                    'fib_level': round(fib_level, 2),
                    'swing_high': round(swing_high, 2),
                    'swing_low': round(swing_low, 2),
                    'drawing_points': [
                        {'date': _to_date(df['ts'].iloc[swing_low_idx]), 'price': swing_low},
                        {'date': _to_date(df['ts'].iloc[swing_high_idx]), 'price': swing_high},
                    ],
                },
            }

    return None


# ── 7. Weekly Pivot Breakout ──────────────────────────────────────────────────

def detect_pivot_breakout(df: pd.DataFrame) -> Optional[Dict]:
    """Price breaks above weekly pivot resistance (R1 or R2)."""
    if len(df) < 10:
        return None

    # Use last week's OHLC (last 5 trading days before today)
    week = df.iloc[-6:-1]
    if len(week) < 3:
        return None

    prev_high  = float(week['high'].max())
    prev_low   = float(week['low'].min())
    prev_close = float(week['close'].iloc[-1])

    pivot = (prev_high + prev_low + prev_close) / 3
    r1 = 2 * pivot - prev_low
    r2 = pivot + (prev_high - prev_low)

    current = float(df['close'].iloc[-1])
    prev_curr = float(df['close'].iloc[-2])
    vol = float(df['volume'].iloc[-1])
    avg_vol = float(df['volume'].iloc[-20:].mean())

    # Breakout above R1 or R2 with volume
    for level, name in [(r1, 'R1'), (r2, 'R2')]:
        if prev_curr < level and current > level and vol > avg_vol * 1.3:
            # Reject if price range over last 20 days is too tight (stock just ranging)
            recent_20 = df.iloc[-20:]
            range_pct = (float(recent_20['high'].max()) - float(recent_20['low'].min())) / float(recent_20['low'].min()) * 100
            if range_pct < 5:
                continue

            entry = current
            sl = round(pivot, 2)
            risk = entry - sl
            if risk <= 0:
                continue
            target = round(entry + risk * 2, 2)
            rr = round((target - entry) / risk, 1)
            if rr < MIN_RR:
                continue

            return {
                'pattern': f'Pivot {name} Breakout',
                'signal_type': 'BUY',
                'buy_price': round(entry, 2),
                'stop_loss': sl,
                'target_price': target,
                'risk_reward': rr,
                'extra': {
                    'status': 'BREAKOUT',
                    'quality': 0.65,
                    'pivot': round(pivot, 2),
                    'r1': round(r1, 2),
                    'r2': round(r2, 2),
                    'drawing_points': None,
                },
            }

    return None


# ── All new detectors ─────────────────────────────────────────────────────────

NEW_DETECTORS = [
    detect_nr7,
    detect_engulfing,
    detect_supertrend,
    detect_macd_crossover,
    detect_rsi_divergence,
    detect_fibonacci_retracement,
    detect_pivot_breakout,
]
