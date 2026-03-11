#!/usr/bin/env python3
"""Fetch quarterly fundamentals from Screener.in, compute fundamental score, store in Supabase.

Data fetched: quarterly sales, profit, OPM, RoE, compounded growth rates.
Score (0-5): sales growth, profit growth, OPM expanding, RoE improving, valuation.

Run weekly (Saturday) — quarterly data doesn't change daily.
"""
import logging
import os
import sys
import time

import httpx
import pandas as pd
import io

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("screener")

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Gecko/20100101 Firefox/133.0"}


def _parse_pct(val) -> float:
    """Parse '16%' or '10%' to float."""
    try:
        return float(str(val).replace('%', '').replace(',', '').strip())
    except Exception:
        return 0.0


def _parse_num(val) -> float:
    try:
        return float(str(val).replace(',', '').replace('+', '').strip())
    except Exception:
        return 0.0


def fetch_screener(symbol: str, client: httpx.Client) -> dict | None:
    """Fetch fundamentals from Screener.in for a single stock."""
    # Try consolidated first, fall back to standalone
    for suffix in ['/consolidated/', '/']:
        url = f"https://www.screener.in/company/{symbol}{suffix}"
        try:
            r = client.get(url, follow_redirects=True)
            if r.status_code == 429:
                time.sleep(5)
                raise Exception("Rate limited")
            if r.status_code != 200:
                continue
            dfs = pd.read_html(io.StringIO(r.text))
            if len(dfs) < 4:
                continue

            result = {'symbol': symbol}

            # Table 0: Quarterly results
            qr = dfs[0]
            qr.columns = [str(c).strip() for c in qr.columns]
            rows_dict = {}
            for _, row in qr.iterrows():
                key = str(row.iloc[0]).strip().lower()
                rows_dict[key] = row

            # Latest quarter OPM
            if 'opm %' in rows_dict:
                opm_row = rows_dict['opm %']
                opms = [_parse_pct(opm_row.iloc[i]) for i in range(1, len(opm_row))]
                opms = [o for o in opms if o != 0]
                if len(opms) >= 4:
                    result['opm_latest'] = opms[-1]
                    # Non-declining: last 4 quarters all >= the one before
                    recent_4 = opms[-4:]
                    result['opm_expanding'] = all(recent_4[i] >= recent_4[i-1] - 1 for i in range(1, len(recent_4)))

            # YoY quarterly sales growth: compare each of last 4 quarters to same quarter last year
            if 'sales +' in rows_dict or 'sales' in rows_dict:
                sales_key = 'sales +' if 'sales +' in rows_dict else 'sales'
                sales_row = rows_dict[sales_key]
                sales_vals = [_parse_num(sales_row.iloc[i]) for i in range(1, len(sales_row))]
                sales_vals = [s for s in sales_vals if s > 0]
                if len(sales_vals) >= 8:
                    # Last 4 quarters YoY growth
                    yoy_growths = []
                    for i in range(-4, 0):
                        curr = sales_vals[i]
                        prev_year = sales_vals[i - 4] if abs(i - 4) <= len(sales_vals) else 0
                        if prev_year > 0:
                            yoy_growths.append(round((curr - prev_year) / prev_year * 100, 1))
                    result['sales_yoy_quarters'] = yoy_growths
                    result['sales_consistent'] = len(yoy_growths) >= 3 and all(g > 10 for g in yoy_growths)
                if len(sales_vals) >= 2:
                    result['sales_qoq_growth'] = round((sales_vals[-1] - sales_vals[-2]) / sales_vals[-2] * 100, 1)

            # YoY quarterly profit growth
            if 'net profit +' in rows_dict or 'net profit' in rows_dict:
                np_key = 'net profit +' if 'net profit +' in rows_dict else 'net profit'
                np_row = rows_dict[np_key]
                np_vals = [_parse_num(np_row.iloc[i]) for i in range(1, len(np_row))]
                if len(np_vals) >= 8:
                    yoy_growths = []
                    for i in range(-4, 0):
                        curr = np_vals[i]
                        prev_year = np_vals[i - 4] if abs(i - 4) <= len(np_vals) else 0
                        if prev_year > 0:
                            yoy_growths.append(round((curr - prev_year) / prev_year * 100, 1))
                    result['profit_yoy_quarters'] = yoy_growths
                    result['profit_consistent'] = len(yoy_growths) >= 3 and all(g > 10 for g in yoy_growths)
                if len(np_vals) >= 2 and np_vals[-2] != 0:
                    result['profit_qoq_growth'] = round((np_vals[-1] - np_vals[-2]) / abs(np_vals[-2]) * 100, 1)

            # Table 2/3: Compounded growth rates
            for df in dfs[2:6]:
                header = str(df.columns[0]).strip().lower()
                if 'sales growth' in header:
                    for _, row in df.iterrows():
                        label = str(row.iloc[0]).strip()
                        if 'TTM' in label:
                            result['sales_growth_ttm'] = _parse_pct(row.iloc[1])
                        elif '3 Years' in label:
                            result['sales_growth_3y'] = _parse_pct(row.iloc[1])
                elif 'profit growth' in header:
                    for _, row in df.iterrows():
                        label = str(row.iloc[0]).strip()
                        if 'TTM' in label:
                            result['profit_growth_ttm'] = _parse_pct(row.iloc[1])
                        elif '3 Years' in label:
                            result['profit_growth_3y'] = _parse_pct(row.iloc[1])
                elif 'return on equity' in header:
                    for _, row in df.iterrows():
                        label = str(row.iloc[0]).strip()
                        if 'Last' in label or '10' in label or '5' in label:
                            continue
                        if '3 Years' in label:
                            result['roe_3y'] = _parse_pct(row.iloc[1])

            # RoE from ratios table (look for it)
            for df in dfs:
                cols = [str(c).lower() for c in df.columns]
                if any('roe' in c or 'return on equity' in c for c in cols):
                    # Annual ratios table
                    for _, row in df.iterrows():
                        key = str(row.iloc[0]).strip().lower()
                        if 'return on equity' in key or 'roe' == key:
                            roe_vals = [_parse_pct(row.iloc[i]) for i in range(-3, 0) if i + len(row) >= 0]
                            roe_vals = [r for r in roe_vals if r != 0]
                            if len(roe_vals) >= 2:
                                result['roe_latest'] = roe_vals[-1]
                                result['roe_improving'] = roe_vals[-1] > roe_vals[0]
                            break

            # Compute fundamental score (0-5)
            score = 0
            # +1: Consistent quarterly sales growth (YoY > 10% for 3+ quarters)
            if result.get('sales_consistent'):
                score += 1
            elif result.get('sales_growth_ttm', 0) > 15:
                score += 1  # Fallback to TTM if quarterly data insufficient

            # +1: Consistent quarterly profit growth
            if result.get('profit_consistent'):
                score += 1
            elif result.get('profit_growth_ttm', 0) > 15:
                score += 1

            # +1: OPM non-declining over last 4 quarters
            if result.get('opm_expanding'):
                score += 1

            # +1: RoE non-declining or > 15%
            if result.get('roe_improving') or result.get('roe_latest', 0) > 15:
                score += 1

            # +1: Exceptional — all of: consistent sales + profit + good RoE
            if result.get('sales_consistent') and result.get('profit_consistent') and result.get('roe_latest', 0) > 15:
                score += 1

            result['fundamental_score'] = score
            return result

        except Exception as e:
            logger.debug(f"{symbol}: {suffix} failed - {e}")
            continue

    return None


def main():
    from app.supabase_client import get_supabase_client
    from scripts.refresh_fundamentals_yf import get_relevant_symbols
    sb = get_supabase_client()

    symbols = get_relevant_symbols()
    # Priority: portfolio + watchlist first, then all tracked stocks
    priority = set()
    
    # Portfolio stocks
    pf = sb.table('market_cache').select('data').eq('sector', '_portfolio').limit(1).execute()
    if pf.data:
        for cat in ('increase', 'new', 'hold', 'trim', 'eliminate'):
            for s in pf.data[0]['data'].get(cat, []):
                priority.add(s['symbol'])
    
    # Watchlist
    wl = sb.table('watchlist').select('symbol').execute()
    if wl.data:
        priority.update(r['symbol'] for r in wl.data)

    # All tracked stocks — skip those already having fresh growth data
    existing = sb.table('fundamentals').select('symbol, updated_at').not_.is_('sales_growth_ttm', 'null').execute()
    from datetime import datetime, timedelta
    stale_cutoff = (datetime.utcnow() - timedelta(days=7)).isoformat()
    fresh = set(r['symbol'] for r in (existing.data or []) if r.get('updated_at', '') > stale_cutoff)
    
    all_tracked = set(s['symbol'] for s in (sb.table('prices').select('symbol').execute().data or []))
    remaining = all_tracked - priority - fresh
    
    symbols = sorted(priority) + sorted(remaining)
    logger.info("Fetching Screener data: %d priority + %d remaining (%d fresh, skipped)", 
                len(priority), len(remaining), len(fresh))

    all_rows = []
    with httpx.Client(headers=HEADERS, timeout=15) as client:
        for i, sym in enumerate(symbols):
            for attempt in range(3):
                try:
                    data = fetch_screener(sym, client)
                    if data:
                        all_rows.append(data)
                    break
                except Exception:
                    if attempt < 2:
                        time.sleep(2 ** attempt)  # 1s, 2s backoff

            if (i + 1) % 100 == 0:
                logger.info("Progress: %d/%d (%d found)", i + 1, len(symbols), len(all_rows))

            time.sleep(0.8)  # 800ms between every request

    # Normalize all rows to have the same keys (PostgREST requires it)
    all_keys = set()
    for row in all_rows:
        all_keys.update(row.keys())
    for row in all_rows:
        for k in all_keys:
            row.setdefault(k, None)

    # Upsert to Supabase — merge with existing fundamentals
    for i in range(0, len(all_rows), 100):
        chunk = all_rows[i:i + 100]
        if chunk:
            sb.table('fundamentals').upsert(chunk, on_conflict='symbol').execute()

    logger.info("Done: %d fundamentals stored", len(all_rows))


if __name__ == "__main__":
    main()
