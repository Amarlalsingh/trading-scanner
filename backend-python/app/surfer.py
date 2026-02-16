"""Surfer stocks: stocks riding above key EMAs with entry/exit signals.

EMAs tracked: 9 (momentum), 20 (swing), 50 (positional)

Entry signal (bounce):
- Price pulls back to within 1.5% of EMA
- Closes above EMA
- Next candle closes above previous candle's high (bounce confirmed)

Exit signal (bearish):
- Two consecutive candles close below EMA
- High of 2nd candle < high of 1st candle (lower high = sellers in control)
"""
import pandas as pd
import ta
from typing import List, Dict

EMA_CONFIGS = [
    (9, '9 EMA', 'momentum'),
    (20, '20 EMA', 'swing'),
    (50, '50 EMA', 'positional'),
]


def detect_surfers(df: pd.DataFrame, symbol: str) -> List[Dict]:
    """Detect if a stock is surfing above key EMAs with entry/exit signals."""
    if len(df) < 55:
        return []

    results = []
    close = df['close']
    high = df['high']
    low = df['low']

    for ema_period, label, style in EMA_CONFIGS:
        ema = ta.trend.EMAIndicator(close, window=ema_period).ema_indicator()
        if ema.isna().iloc[-1]:
            continue

        ema_val = float(ema.iloc[-1])
        current = float(close.iloc[-1])

        # Check last 60 candles: how many closed above EMA?
        lookback = min(60, len(df))
        recent = df.iloc[-lookback:]
        recent_ema = ema.iloc[-lookback:]
        above_count = int((recent['close'] > recent_ema).sum())
        above_pct = above_count / lookback * 100

        if above_pct < 65:
            continue  # not a surfer

        # Count bounces: price within 1.5% of EMA then next candle moves up
        bounces = 0
        for i in range(1, lookback - 1):
            c = float(recent['close'].iloc[i])
            lo = float(recent['low'].iloc[i])
            e = float(recent_ema.iloc[i])
            if e > 0 and (lo <= e * 1.015 and c > e):  # wick touched EMA zone, closed above
                next_c = float(recent['close'].iloc[i + 1])
                if next_c > c:  # bounced up
                    bounces += 1

        if bounces < 2:
            continue

        # ── Entry signal: bounce off EMA ──
        entry_signal = False
        # Yesterday: price pulled back near EMA (low within 1.5% of EMA, closed above)
        c_prev = float(close.iloc[-2])
        lo_prev = float(low.iloc[-2])
        h_prev = float(high.iloc[-2])
        e_prev = float(ema.iloc[-2])
        # Today: closed above yesterday's high (bounce confirmed)
        if (e_prev > 0 and lo_prev <= e_prev * 1.015 and c_prev > e_prev
                and current > h_prev):
            entry_signal = True

        # Also check if currently at EMA (potential entry tomorrow)
        near_ema = abs(current - ema_val) / ema_val < 0.015 and current > ema_val

        # ── Exit signal: bearish ──
        c1 = float(close.iloc[-2])
        c2 = float(close.iloc[-1])
        h1 = float(high.iloc[-2])
        h2 = float(high.iloc[-1])
        e1 = float(ema.iloc[-2])
        e2 = float(ema.iloc[-1])

        exit_signal = c1 < e1 and c2 < e2 and h2 < h1

        # Status
        if exit_signal:
            status = 'EXIT'
        elif entry_signal:
            status = 'ENTRY'
        elif near_ema:
            status = 'NEAR_EMA'
        elif current > ema_val:
            status = 'SURFING'
        else:
            status = 'CAUTION'

        results.append({
            'symbol': symbol,
            'ema': label,
            'style': style,
            'ema_period': ema_period,
            'ema_value': round(ema_val, 2),
            'price': round(current, 2),
            'distance_pct': round((current - ema_val) / ema_val * 100, 1),
            'above_pct': round(above_pct, 0),
            'bounces': bounces,
            'status': status,
        })

    return results
