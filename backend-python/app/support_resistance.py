"""Detect support and resistance levels from pivot highs/lows."""
import pandas as pd
from typing import List, Dict


def detect_sr_levels(df: pd.DataFrame, max_levels: int = 6) -> List[Dict]:
    """Find major support/resistance levels by clustering pivot highs and lows.
    
    Returns list of {'price': float, 'type': 'support'|'resistance', 'strength': int}
    sorted by strength (number of touches).
    """
    if len(df) < 30:
        return []

    close = df['close']
    high = df['high']
    low = df['low']
    current = float(close.iloc[-1])

    # Find pivot highs (resistance) and pivot lows (support) at 10-bar lookback
    pivots = []
    for i in range(10, len(df) - 10):
        if float(high.iloc[i]) == float(high.iloc[i-10:i+11].max()):
            pivots.append(('R', float(high.iloc[i])))
        if float(low.iloc[i]) == float(low.iloc[i-10:i+11].min()):
            pivots.append(('S', float(low.iloc[i])))

    if not pivots:
        return []

    # Cluster nearby levels (within 1.5% of each other)
    levels = []
    used = [False] * len(pivots)
    for i in range(len(pivots)):
        if used[i]:
            continue
        cluster_prices = [pivots[i][1]]
        cluster_type = pivots[i][0]
        used[i] = True
        for j in range(i + 1, len(pivots)):
            if used[j]:
                continue
            if abs(pivots[j][1] - pivots[i][1]) / pivots[i][1] < 0.015:
                cluster_prices.append(pivots[j][1])
                used[j] = True
        avg_price = round(sum(cluster_prices) / len(cluster_prices), 2)
        # Determine if support or resistance relative to current price
        sr_type = 'resistance' if avg_price > current else 'support'
        levels.append({
            'price': avg_price,
            'type': sr_type,
            'strength': len(cluster_prices),
        })

    # Sort by strength, take top levels
    levels.sort(key=lambda l: l['strength'], reverse=True)

    # Filter: only keep levels within 30% of current price (avoids ancient S/R like MCX 1000 vs 2200)
    levels = [l for l in levels if abs(l['price'] - current) / current <= 0.30]

    # Keep top N, but ensure mix of support and resistance
    supports = [l for l in levels if l['type'] == 'support'][:max_levels // 2]
    resistances = [l for l in levels if l['type'] == 'resistance'][:max_levels // 2]
    result = supports + resistances
    result.sort(key=lambda l: l['price'])
    return result
