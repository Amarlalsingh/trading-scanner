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
    """Get period-wise performance for sectoral indices from Supabase indices table."""
    from .supabase_client import get_supabase_client
    sb = get_supabase_client()

    sectors = [
        'Nifty 50', 'NIFTY Midcap 100', 'NIFTY Smallcap 100', 'Nifty Bank',
        'Nifty Financial Services', 'Nifty IT', 'Nifty Pharma', 'Nifty Metal',
        'Nifty Auto', 'Nifty Energy', 'Nifty Infrastructure', 'Nifty FMCG',
        'Nifty Realty',
    ]

    PERIODS = [(1, '1d'), (5, '1w'), (20, '1m'), (60, '3m'), (120, '6m'), (252, '1y')]

    results = []
    for sector in sectors:
        try:
            r = sb.table('indices').select('date,close').eq('name', sector).order('date', desc=True).limit(260).execute()
            if not r.data or len(r.data) < 2:
                continue
            rows = sorted(r.data, key=lambda x: x['date'])
            current_close = float(rows[-1]['close'])

            # Period changes
            changes = {}
            for days, label in PERIODS:
                idx = max(0, len(rows) - 1 - days)
                old_close = float(rows[idx]['close'])
                if old_close > 0 and len(rows) > days:
                    changes[label] = round((current_close - old_close) / old_close * 100, 1)

            # Weekly changes for momentum direction (backward compat)
            weekly_changes = []
            for w in range(1, weeks + 1):
                idx = max(0, len(rows) - 1 - (w * 5))
                old_close = float(rows[idx]['close'])
                if old_close > 0:
                    weekly_changes.append(round((current_close - old_close) / old_close * 100, 1))

            prev_close = float(rows[-2]['close']) if len(rows) >= 2 else current_close
            daily_change = round((current_close - prev_close) / prev_close * 100, 2) if prev_close > 0 else 0

            # Last 5 daily changes for bar chart
            daily_changes = []
            for d in range(1, min(6, len(rows))):
                c = float(rows[-d]['close'])
                p = float(rows[-d-1]['close']) if d + 1 <= len(rows) else c
                if p > 0:
                    daily_changes.append(round((c - p) / p * 100, 1))
            daily_changes.reverse()  # oldest to newest

            results.append({
                'sector': sector,
                'close': round(current_close, 1),
                'daily_change': daily_change,
                'daily_changes': daily_changes,
                'pe': None,
                'changes': changes,
                'weekly_changes': weekly_changes,
                'avg_weekly': round(sum(weekly_changes) / len(weekly_changes), 1) if weekly_changes else 0,
                'momentum': round(2 * weekly_changes[0] - weekly_changes[1], 1) if len(weekly_changes) >= 2 else 0,
            })
        except Exception:
            continue

    results.sort(key=lambda r: r['avg_weekly'], reverse=True)
    return results


# ── 3. RELATIVE STRENGTH ───────────────────────────────

def get_relative_strength(symbols: List[str], period_days: int = 60) -> List[Dict]:
    """Calculate relative strength: how much a stock outperforms Nifty 50.

    RS = (stock % change over period) - (Nifty 50 % change over period)
    Uses indices table in Supabase for reliable Nifty data.
    """
    from .supabase_client import get_supabase_client
    sb = get_supabase_client()

    # Get Nifty 50 change from indices table
    nifty_change = 0
    nifty_changes: Dict[str, float] = {}
    try:
        r = sb.table('indices').select('date,close').eq('name', 'Nifty 50').order('date', desc=True).limit(260).execute()
        if r.data and len(r.data) >= 2:
            n_now = float(r.data[0]['close'])
            n_old = float(r.data[-1]['close'])
            nifty_change = (n_now - n_old) / n_old * 100
            for p, label in [(5, '1w'), (20, '1m'), (60, '3m'), (120, '6m'), (252, '1y')]:
                if len(r.data) > p:
                    n_old = float(r.data[min(p, len(r.data)-1)]['close'])
                    nifty_changes[label] = (n_now - n_old) / n_old * 100
    except Exception:
        pass

    # Get stock prices — use split-adjusted EOD2 data
    from .ingest import _read_eod2_csv, _adjust_splits
    daily_dir = os.path.join(EOD2_ROOT, "eod2_data", "daily")

    results = []
    for sym in symbols:
        csv_path = os.path.join(daily_dir, f"{sym.lower()}.csv")
        if not os.path.isfile(csv_path):
            csv_path = os.path.join(daily_dir, f"{sym}.csv")
        if not os.path.isfile(csv_path):
            continue

        try:
            df = _read_eod2_csv(csv_path)
            if len(df) < period_days:
                continue
            df = _adjust_splits(df.copy(), sym)
            df = df.sort_values('date')

            current = float(df['close'].iloc[-1])
            old = float(df['close'].iloc[-min(period_days, len(df))])
            stock_change = (current - old) / old * 100
            rs = stock_change - nifty_change

            changes = {}
            rs_by_period = {}
            for p, label in [(5, '1w'), (20, '1m'), (60, '3m'), (120, '6m'), (252, '1y')]:
                if len(df) >= p:
                    c = (current - float(df['close'].iloc[-p])) / float(df['close'].iloc[-p]) * 100
                    changes[label] = round(c, 1)
                    rs_by_period[label] = round(c - nifty_changes.get(label, nifty_change), 1)

            results.append({
                'symbol': sym,
                'price': round(current, 1),
                'rs': round(rs, 1),
                'rs_periods': rs_by_period,
                'stock_change': round(stock_change, 1),
                'nifty_change': round(nifty_change, 1),
                'changes': changes,
            })
        except Exception:
            continue

    results.sort(key=lambda r: r['rs'], reverse=True)
    return results


def compute_full_universe_rs(adjusted_data: dict, period_days: int = 60, top_n: int = 50) -> List[Dict]:
    """Compute RS for ALL stocks using already-loaded adjusted data. Returns top N.
    Also fetches sector from fundamentals table for sector-wise grouping."""
    from .supabase_client import get_supabase_client
    sb = get_supabase_client()

    # Get Nifty 50 change for each period
    nifty_changes = {}
    try:
        r = sb.table('indices').select('date,close').eq('name', 'Nifty 50').order('date', desc=True).limit(260).execute()
        if r.data and len(r.data) >= 2:
            n_now = float(r.data[0]['close'])
            for p, label in [(5, '1w'), (20, '1m'), (60, '3m'), (120, '6m'), (252, '1y')]:
                if len(r.data) > p:
                    n_old = float(r.data[min(p, len(r.data)-1)]['close'])
                    nifty_changes[label] = (n_now - n_old) / n_old * 100
    except Exception:
        pass

    # Sector lookup
    sectors = {}
    try:
        r = sb.table('fundamentals').select('symbol,sector,market_cap').execute()
        sectors = {row['symbol']: row.get('sector') or '' for row in (r.data or [])}
        mcaps = {row['symbol']: row.get('market_cap') for row in (r.data or [])}
    except Exception:
        pass

    results = []
    RS_PERIODS = [(5, '1w'), (20, '1m'), (60, '3m'), (120, '6m'), (252, '1y')]

    for symbol, df in adjusted_data.items():
        df = df.sort_values('date')
        if len(df) < 20:
            continue
        try:
            current = float(df['close'].iloc[-1])

            changes = {}
            rs_by_period = {}
            for p, label in RS_PERIODS:
                if len(df) >= p:
                    old = float(df['close'].iloc[-p])
                    stock_chg = (current - old) / old * 100
                    changes[label] = round(stock_chg, 1)
                    nifty_chg = nifty_changes.get(label, 0)
                    rs_by_period[label] = round(stock_chg - nifty_chg, 1)

            # Default RS = 3m (or longest available)
            rs = rs_by_period.get('3m', rs_by_period.get('1m', rs_by_period.get('1w', 0)))

            results.append({
                'symbol': symbol,
                'price': round(current, 1),
                'rs': rs,
                'rs_periods': rs_by_period,
                'changes': changes,
                'sector': sectors.get(symbol, ''),
                'mcap': mcaps.get(symbol),
            })
        except Exception:
            continue

    results.sort(key=lambda r: r['rs'], reverse=True)

    # Per-sector top 10
    by_sector: Dict[str, List[Dict]] = {}
    for r in results:
        sec = r.get('sector', '')
        if sec:
            by_sector.setdefault(sec, []).append(r)
    sector_top = {sec: stocks[:30] for sec, stocks in by_sector.items()}

    return results[:top_n], sector_top


# ── 4. MARKET BREADTH ──────────────────────────────────

def compute_market_breadth(adjusted_data: dict, mcaps: dict = None) -> Dict:
    """Compute market breadth: % above 20/50/200 SMA, new 52W highs/lows, advance/decline.
    adjusted_data = {symbol: DataFrame} from ingest.
    mcaps = {symbol: market_cap_value} for mcap segmentation."""

    above_200 = 0
    above_50 = 0
    above_20 = 0
    new_highs = 0
    new_lows = 0
    advancing = 0
    declining = 0
    total = 0
    high_stocks = []
    low_stocks = []
    adv_stocks = []
    dec_stocks = []

    # Market cap segmented breadth
    mcaps = mcaps or {}
    MCAP_LARGE = 20_000_000_000   # 20,000 cr
    MCAP_MID   =  5_000_000_000   #  5,000 cr
    mcap_buckets = {
        'large': {'total': 0, 'above_50': 0, 'above_200': 0},
        'mid':   {'total': 0, 'above_50': 0, 'above_200': 0},
        'small': {'total': 0, 'above_50': 0, 'above_200': 0},
    }

    for symbol, df in adjusted_data.items():
        df = df.sort_values('date')
        if len(df) < 200:
            continue
        total += 1
        close = float(df['close'].iloc[-1])
        prev_close = float(df['close'].iloc[-2]) if len(df) >= 2 else close
        sma20 = float(df['close'].rolling(20).mean().iloc[-1])
        sma50 = float(df['close'].rolling(50).mean().iloc[-1])
        sma200 = float(df['close'].rolling(200).mean().iloc[-1])
        chg_pct = round((close - prev_close) / prev_close * 100, 1) if prev_close else 0

        if close > sma200: above_200 += 1
        if close > sma50: above_50 += 1
        if close > sma20: above_20 += 1

        # Mcap bucket
        mc = mcaps.get(symbol)
        if mc:
            bucket = 'large' if mc >= MCAP_LARGE else 'mid' if mc >= MCAP_MID else 'small'
            mcap_buckets[bucket]['total'] += 1
            if close > sma50: mcap_buckets[bucket]['above_50'] += 1
            if close > sma200: mcap_buckets[bucket]['above_200'] += 1

        if close > prev_close:
            advancing += 1
            adv_stocks.append({'s': symbol, 'c': chg_pct})
        elif close < prev_close:
            declining += 1
            dec_stocks.append({'s': symbol, 'c': chg_pct})

        high_52w = float(df['high'].iloc[-252:].max())
        low_52w = float(df['low'].iloc[-252:].min())
        recent_high = float(df['high'].iloc[-5:].max())
        recent_low = float(df['low'].iloc[-5:].min())
        if recent_high >= high_52w * 0.99:
            new_highs += 1
            high_stocks.append({'s': symbol, 'c': chg_pct})
        if recent_low <= low_52w * 1.01:
            new_lows += 1
            low_stocks.append({'s': symbol, 'c': chg_pct})

    if total == 0:
        return {}

    hl_ratio = round(new_highs / max(new_lows, 1), 2)

    # Sort and limit stock lists
    high_stocks.sort(key=lambda x: x['c'], reverse=True)
    low_stocks.sort(key=lambda x: x['c'])
    adv_stocks.sort(key=lambda x: x['c'], reverse=True)
    dec_stocks.sort(key=lambda x: x['c'])

    # Compute mcap breadth percentages
    mcap_breadth = {}
    for bucket, d in mcap_buckets.items():
        t = d['total']
        if t > 0:
            mcap_breadth[bucket] = {
                'total': t,
                'above_50_pct': round(d['above_50'] / t * 100, 1),
                'above_200_pct': round(d['above_200'] / t * 100, 1),
            }

    return {
        'total': total,
        'above_200_sma': above_200,
        'above_200_pct': round(above_200 / total * 100, 1),
        'above_50_sma': above_50,
        'above_50_pct': round(above_50 / total * 100, 1),
        'above_20_sma': above_20,
        'above_20_pct': round(above_20 / total * 100, 1),
        'new_52w_highs': new_highs,
        'new_52w_lows': new_lows,
        'hl_ratio': hl_ratio,
        'advancing': advancing,
        'declining': declining,
        'high_stocks': high_stocks[:50],
        'low_stocks': low_stocks[:50],
        'adv_stocks': adv_stocks[:50],
        'dec_stocks': dec_stocks[:50],
        'mcap_breadth': mcap_breadth,
    }


# ── 5. FII/DII FLOWS ──────────────────────────────────

def fetch_fii_dii() -> Optional[Dict]:
    """Fetch FII/DII cash market data from NSE."""
    import requests
    try:
        s = requests.Session()
        s.headers.update({'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'})
        s.get('https://www.nseindia.com/', timeout=5)
        r = s.get('https://www.nseindia.com/api/fiidiiTradeReact', timeout=10)
        if r.status_code != 200:
            logger.warning("FII/DII fetch failed: %s", r.status_code)
            return None
        rows = r.json()
        if not rows:
            return None

        # Parse into structured format: list of {date, fii_net, dii_net, fii_buy, fii_sell, dii_buy, dii_sell}
        by_date: Dict[str, Dict] = {}
        for row in rows:
            cat = row.get('category', '')
            date_str = row.get('date', '')
            net = float(row.get('netValue', '0').replace(',', ''))
            buy = float(row.get('buyValue', '0').replace(',', ''))
            sell = float(row.get('sellValue', '0').replace(',', ''))
            d = by_date.setdefault(date_str, {'date': date_str})
            if 'FII' in cat or 'FPI' in cat:
                d['fii_net'] = round(net, 2)
                d['fii_buy'] = round(buy, 2)
                d['fii_sell'] = round(sell, 2)
            elif 'DII' in cat:
                d['dii_net'] = round(net, 2)
                d['dii_buy'] = round(buy, 2)
                d['dii_sell'] = round(sell, 2)

        result = sorted(by_date.values(), key=lambda x: x['date'], reverse=True)
        return result[:30]  # last 30 trading days
    except Exception:
        logger.exception("FII/DII fetch error")
        return None
