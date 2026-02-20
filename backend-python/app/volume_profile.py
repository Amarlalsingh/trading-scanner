"""Volume Profile: find high-volume nodes (supply/demand zones) from OHLCV data."""
import pandas as pd
import numpy as np
from typing import Optional, Tuple


def compute_volume_zones(df: pd.DataFrame, num_bins: int = 50,
                         lookback: int = 200) -> list[dict]:
    """Build volume profile and return high-volume nodes (HVNs).

    Each bar's volume is distributed across its high-low range.
    Returns list of {'price': float, 'volume': float, 'type': 'supply'|'demand'}
    sorted by volume descending.
    """
    seg = df.tail(lookback).reset_index(drop=True)
    if len(seg) < 30:
        return []

    current = float(seg['close'].iloc[-1])
    lo = float(seg['low'].min())
    hi = float(seg['high'].max())
    if hi <= lo:
        return []

    # Build volume-at-price histogram
    edges = np.linspace(lo, hi, num_bins + 1)
    vol_at_price = np.zeros(num_bins)

    for _, row in seg.iterrows():
        bar_lo, bar_hi, vol = float(row['low']), float(row['high']), float(row['volume'])
        if bar_hi <= bar_lo or vol <= 0:
            continue
        # Distribute volume across bins this bar spans
        for b in range(num_bins):
            bin_lo, bin_hi = edges[b], edges[b + 1]
            overlap = max(0, min(bar_hi, bin_hi) - max(bar_lo, bin_lo))
            bar_range = bar_hi - bar_lo
            if bar_range > 0:
                vol_at_price[b] += vol * (overlap / bar_range)

    # Find HVNs: bins with volume > 1.5x median
    median_vol = float(np.median(vol_at_price))
    if median_vol <= 0:
        return []

    zones = []
    for b in range(num_bins):
        if vol_at_price[b] > median_vol * 1.5:
            price = round((edges[b] + edges[b + 1]) / 2, 2)
            zones.append({
                'price': price,
                'volume': round(float(vol_at_price[b])),
                'type': 'supply' if price > current else 'demand',
            })

    # Cluster adjacent bins into single zones
    if not zones:
        return []
    zones.sort(key=lambda z: z['price'])
    clustered = [zones[0]]
    for z in zones[1:]:
        prev = clustered[-1]
        bin_width = (hi - lo) / num_bins
        if z['price'] - prev['price'] < bin_width * 2:
            # Merge: keep the higher-volume price
            if z['volume'] > prev['volume']:
                prev['price'] = z['price']
            prev['volume'] += z['volume']
        else:
            clustered.append(z)

    # Re-classify after clustering
    for z in clustered:
        z['type'] = 'supply' if z['price'] > current else 'demand'

    clustered.sort(key=lambda z: z['volume'], reverse=True)
    return clustered


def nearest_supply_zone(df: pd.DataFrame, above_price: float,
                        max_pct: float = 0.20) -> Optional[float]:
    """Return price of the nearest high-volume supply zone above above_price.
    Returns None if no zone found within max_pct."""
    zones = compute_volume_zones(df)
    candidates = [z for z in zones
                  if z['price'] > above_price
                  and (z['price'] - above_price) / above_price <= max_pct]
    if not candidates:
        return None
    # Nearest by price
    candidates.sort(key=lambda z: z['price'])
    return candidates[0]['price']


def nearest_demand_zone(df: pd.DataFrame, below_price: float,
                        max_pct: float = 0.20) -> Optional[float]:
    """Return price of the nearest high-volume demand zone below below_price.
    Returns None if no zone found within max_pct."""
    zones = compute_volume_zones(df)
    candidates = [z for z in zones
                  if z['price'] < below_price
                  and (below_price - z['price']) / below_price <= max_pct]
    if not candidates:
        return None
    # Nearest by price (highest demand zone below)
    candidates.sort(key=lambda z: z['price'], reverse=True)
    return candidates[0]['price']
