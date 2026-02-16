"""Surfer stocks: stocks consistently taking support on key EMAs.

A surfer stock rides above its 20 EMA (or 50 EMA), bouncing off it repeatedly.

Detection:
- Price has been above the EMA for most of the last N candles
- Multiple touches/bounces off the EMA (close approaches EMA then moves away)
- Currently still above the EMA

Exit signal (bearish):
- Two consecutive candles close below the key EMA
- High of 2nd candle < high of 1st candle (lower high = sellers in control)
"""
import pandas as pd
import ta
from typing import List, Dict


def detect_surfers(df: pd.DataFrame, symbol: str) -> List[Dict]:
    """Detect if a stock is surfing above key EMAs."""
    if len(df) < 50:
        return []

    results = []
    close = df['close']
    high = df['high']

    for ema_period, label in [(20, '20 EMA'), (50, '50 EMA')]:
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

        if above_pct < 70:
            continue  # not a surfer — needs 70%+ candles above EMA

        # Count bounces: close within 2% of EMA then next candle moves up
        bounces = 0
        for i in range(1, lookback - 1):
            c = float(recent['close'].iloc[i])
            e = float(recent_ema.iloc[i])
            if e > 0 and abs(c - e) / e < 0.02:  # within 2% of EMA
                next_c = float(recent['close'].iloc[i + 1])
                if next_c > c:  # bounced up
                    bounces += 1

        if bounces < 2:
            continue  # need at least 2 bounces

        # Check exit signal
        c1 = float(close.iloc[-2])  # yesterday
        c2 = float(close.iloc[-1])  # today
        h1 = float(high.iloc[-2])
        h2 = float(high.iloc[-1])
        e1 = float(ema.iloc[-2])
        e2 = float(ema.iloc[-1])

        exit_signal = False
        if c1 < e1 and c2 < e2 and h2 < h1:
            exit_signal = True

        status = 'EXIT' if exit_signal else 'SURFING' if current > ema_val else 'CAUTION'

        results.append({
            'symbol': symbol,
            'ema': label,
            'ema_period': ema_period,
            'ema_value': round(ema_val, 2),
            'price': round(current, 2),
            'distance_pct': round((current - ema_val) / ema_val * 100, 1),
            'above_pct': round(above_pct, 0),
            'bounces': bounces,
            'status': status,
        })

    return results
