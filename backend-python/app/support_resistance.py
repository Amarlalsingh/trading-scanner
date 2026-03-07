"""Detect support and resistance levels from pivot highs/lows."""
import pandas as pd
from typing import List, Dict


def detect_sr_levels(df: pd.DataFrame, max_levels: int = 6) -> List[Dict]:
    """Find major support/resistance levels by clustering pivot highs and lows.

    Uses recent price history (last 200 bars) and weights recency so that
    ancient levels from a different price regime don't dominate.

    Returns list of {'price': float, 'type': 'support'|'resistance', 'strength': int}
    sorted by price.
    """
    if len(df) < 30:
        return []

    # Use last 200 bars for relevance — avoids stale levels from old price regimes
    recent = df.tail(200).reset_index(drop=True)
    close = recent['close']
    high = recent['high']
    low = recent['low']
    current = float(close.iloc[-1])
    n = len(recent)

    # Find pivot highs and pivot lows with 5-bar lookback (more sensitive for recent data)
    bar_window = 5
    pivots = []
    for i in range(bar_window, n - bar_window):
        h = float(high.iloc[i])
        l = float(low.iloc[i])
        ts = str(recent['ts'].iloc[i].date()) if hasattr(recent['ts'].iloc[i], 'date') else str(recent['ts'].iloc[i])[:10]
        if h == float(high.iloc[i - bar_window:i + bar_window + 1].max()):
            pivots.append(('R', h, i, ts))
        if l == float(low.iloc[i - bar_window:i + bar_window + 1].min()):
            pivots.append(('S', l, i, ts))

    if not pivots:
        return []

    # Cluster nearby levels (within 1.5% of each other)
    levels = []
    used = [False] * len(pivots)
    for i in range(len(pivots)):
        if used[i]:
            continue
        cluster_prices = [pivots[i][1]]
        cluster_indices = [pivots[i][2]]
        cluster_dates = [pivots[i][3]]
        used[i] = True
        for j in range(i + 1, len(pivots)):
            if used[j]:
                continue
            if abs(pivots[j][1] - pivots[i][1]) / pivots[i][1] < 0.015:
                cluster_prices.append(pivots[j][1])
                cluster_indices.append(pivots[j][2])
                cluster_dates.append(pivots[j][3])
                used[j] = True
        avg_price = round(sum(cluster_prices) / len(cluster_prices), 2)
        # Recency boost: most recent touch index as fraction of total bars
        recency = max(cluster_indices) / n
        # Score = touches + recency bonus (recent levels score higher)
        score = len(cluster_prices) + recency * 2
        sr_type = 'resistance' if avg_price > current else 'support'
        # Origin = earliest pivot date in this cluster
        origin_date = min(cluster_dates)
        levels.append({
            'price': avg_price,
            'type': sr_type,
            'strength': len(cluster_prices),
            'origin': origin_date,
            '_score': score,
        })

    # Filter: only keep levels within 20% of current price
    levels = [l for l in levels if abs(l['price'] - current) / current <= 0.20]

    # Sort by score (touches + recency)
    levels.sort(key=lambda l: l['_score'], reverse=True)

    # Keep top N with mix of support and resistance
    supports = [l for l in levels if l['type'] == 'support'][:max_levels // 2]
    resistances = [l for l in levels if l['type'] == 'resistance'][:max_levels // 2]

    # Add 52-week high as resistance if no resistance found above current price
    high_52w = float(df.tail(250)['high'].max()) if len(df) >= 50 else float(high.max())
    if high_52w > current * 1.005:  # at least 0.5% above
        already_has = any(abs(r['price'] - high_52w) / high_52w < 0.015 for r in resistances)
        if not already_has:
            high_52w_date = str(df.loc[df['high'] == df.tail(250)['high'].max(), 'ts'].iloc[-1])[:10] if len(df) >= 50 else str(recent['ts'].iloc[0])[:10]
            resistances.append({
                'price': round(high_52w, 2),
                'type': 'resistance',
                'strength': 1,
                'origin': high_52w_date,
            })

    result = supports + resistances
    # Remove internal score key
    for l in result:
        l.pop('_score', None)
    result.sort(key=lambda l: l['price'])
    return result
