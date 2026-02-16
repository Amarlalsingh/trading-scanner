"""Delivery data and sector/relative strength analysis using EOD2 data.

Features:
1. Delivery % for individual stocks (confirmation signal)
2. Sector strength (week-over-week index performance)
3. Relative strength (stocks outperforming their sector)
"""
import os
import logging
import pandas as pd
from datetime import datetime
from typing import Dict, List, Optional
from glob import glob

logger = logging.getLogger("market_data")

EOD2_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "eod2", "src"))


def _get_delivery_dir():
    """Find the latest year's delivery directory."""
    base = os.path.join(EOD2_ROOT, "nseDelivery")
    years = sorted(os.listdir(base)) if os.path.isdir(base) else []
    return os.path.join(base, years[-1]) if years else None


def _get_index_dir():
    base = os.path.join(EOD2_ROOT, "nseIndices")
    years = sorted(os.listdir(base)) if os.path.isdir(base) else []
    return os.path.join(base, years[-1]) if years else None


# ── 1. DELIVERY DATA ───────────────────────────────────

def get_delivery_pct(symbol: str, days: int = 5) -> Dict:
    """Get recent delivery % for a symbol from NSE delivery files."""
    dlv_dir = _get_delivery_dir()
    if not dlv_dir:
        return {}

    files = sorted(glob(os.path.join(dlv_dir, "sec_bhavdata_full_*.csv")))[-days:]
    records = []
    for f in files:
        try:
            df = pd.read_csv(f, skipinitialspace=True)
            df.columns = [c.strip() for c in df.columns]
            row = df[df['SYMBOL'].str.strip() == symbol]
            if not row.empty:
                r = row.iloc[0]
                records.append({
                    'date': str(r.get('DATE1', '')).strip(),
                    'delivery_pct': float(r['DELIV_PER']),
                    'delivery_qty': int(r['DELIV_QTY']),
                    'total_qty': int(r['TTL_TRD_QNTY']),
                    'close': float(r['CLOSE_PRICE']),
                })
        except Exception:
            continue

    if not records:
        return {}

    avg_dlv = sum(r['delivery_pct'] for r in records) / len(records)
    latest = records[-1]
    return {
        'delivery_pct': round(latest['delivery_pct'], 1),
        'avg_delivery_pct': round(avg_dlv, 1),
        'delivery_strong': latest['delivery_pct'] > 50,
        'days': len(records),
    }


# ── 2. SECTOR STRENGTH ─────────────────────────────────

def get_sector_performance(weeks: int = 4) -> List[Dict]:
    """Get week-over-week performance for all sectoral indices."""
    idx_dir = _get_index_dir()
    if not idx_dir:
        return []

    files = sorted(glob(os.path.join(idx_dir, "ind_close_all_*.csv")))
    if not files:
        return []

    # Read latest and N weeks ago
    latest_df = pd.read_csv(files[-1])
    latest_df.columns = [c.strip() for c in latest_df.columns]

    # Sectors we care about
    sectors_file = os.path.join(EOD2_ROOT, "data", "sectors.csv")
    if not os.path.isfile(sectors_file):
        return []
    sector_names = [s.strip() for s in open(sectors_file).readlines() if s.strip()]

    results = []
    for sector in sector_names:
        row = latest_df[latest_df['Index Name'] == sector]
        if row.empty:
            continue

        current_close = float(row.iloc[0]['Closing Index Value'])
        current_pe = row.iloc[0].get('P/E', '')
        current_change = row.iloc[0].get('Change(%)', 0)

        # Find weekly changes
        weekly_changes = []
        for w in range(1, weeks + 1):
            idx = max(0, len(files) - 1 - (w * 5))  # ~5 trading days per week
            if idx < 0 or idx >= len(files):
                continue
            try:
                old_df = pd.read_csv(files[idx])
                old_df.columns = [c.strip() for c in old_df.columns]
                old_row = old_df[old_df['Index Name'] == sector]
                if not old_row.empty:
                    old_close = float(old_row.iloc[0]['Closing Index Value'])
                    pct = (current_close - old_close) / old_close * 100
                    weekly_changes.append(round(pct, 1))
            except Exception:
                continue

        results.append({
            'sector': sector,
            'close': round(current_close, 1),
            'daily_change': float(current_change) if current_change else 0,
            'pe': float(current_pe) if current_pe and str(current_pe).replace('.', '').isdigit() else None,
            'weekly_changes': weekly_changes,  # [1w, 2w, 3w, 4w]
            'avg_weekly': round(sum(weekly_changes) / len(weekly_changes), 1) if weekly_changes else 0,
        })

    # Sort by average weekly performance
    results.sort(key=lambda r: r['avg_weekly'], reverse=True)
    return results


# ── 3. RELATIVE STRENGTH ───────────────────────────────

def get_relative_strength(symbols: List[str], period_days: int = 60) -> List[Dict]:
    """Calculate relative strength: how much a stock outperforms Nifty 50.

    RS = (stock % change over period) - (Nifty 50 % change over period)
    High RS = stock is outperforming the market.
    """
    daily_dir = os.path.join(EOD2_ROOT, "eod2_data", "daily")
    if not os.path.isdir(daily_dir):
        return []

    # Get Nifty 50 performance from index data
    idx_dir = _get_index_dir()
    nifty_change = 0
    if idx_dir:
        files = sorted(glob(os.path.join(idx_dir, "ind_close_all_*.csv")))
        if len(files) >= 2:
            try:
                latest = pd.read_csv(files[-1])
                latest.columns = [c.strip() for c in latest.columns]
                old_idx = max(0, len(files) - 1 - period_days)
                old = pd.read_csv(files[old_idx])
                old.columns = [c.strip() for c in old.columns]
                n_now = latest[latest['Index Name'] == 'Nifty 50']['Closing Index Value'].iloc[0]
                n_old = old[old['Index Name'] == 'Nifty 50']['Closing Index Value'].iloc[0]
                nifty_change = (float(n_now) - float(n_old)) / float(n_old) * 100
            except Exception:
                pass

    results = []
    for sym in symbols:
        csv_path = os.path.join(daily_dir, f"{sym.lower()}.csv")
        if not os.path.isfile(csv_path):
            csv_path = os.path.join(daily_dir, f"{sym}.csv")
        if not os.path.isfile(csv_path):
            continue

        try:
            df = pd.read_csv(csv_path)
            df.columns = [c.strip().lower() for c in df.columns]
            if len(df) < period_days:
                continue

            current = float(df['close'].iloc[-1])
            old = float(df['close'].iloc[-min(period_days, len(df))])
            stock_change = (current - old) / old * 100
            rs = stock_change - nifty_change

            # Also compute shorter periods for momentum
            changes = {}
            for p, label in [(5, '1w'), (20, '1m'), (60, '3m')]:
                if len(df) >= p:
                    c = (current - float(df['close'].iloc[-p])) / float(df['close'].iloc[-p]) * 100
                    changes[label] = round(c, 1)

            results.append({
                'symbol': sym,
                'price': round(current, 1),
                'rs': round(rs, 1),
                'stock_change': round(stock_change, 1),
                'nifty_change': round(nifty_change, 1),
                'changes': changes,
            })
        except Exception:
            continue

    results.sort(key=lambda r: r['rs'], reverse=True)
    return results
