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
                # Last 4 quarters OPM
                opms = [_parse_pct(opm_row.iloc[i]) for i in range(-4, 0) if i + len(opm_row) >= 0]
                opms = [o for o in opms if o != 0]
                if opms:
                    result['opm_latest'] = opms[-1]
                    result['opm_expanding'] = len(opms) >= 2 and opms[-1] > opms[0]

            # Latest quarter sales and profit
            if 'sales +' in rows_dict or 'sales' in rows_dict:
                sales_key = 'sales +' if 'sales +' in rows_dict else 'sales'
                sales_row = rows_dict[sales_key]
                sales_vals = [_parse_num(sales_row.iloc[i]) for i in range(-4, 0) if i + len(sales_row) >= 0]
                sales_vals = [s for s in sales_vals if s > 0]
                if len(sales_vals) >= 2:
                    result['sales_qoq_growth'] = round((sales_vals[-1] - sales_vals[-2]) / sales_vals[-2] * 100, 1)

            if 'net profit +' in rows_dict or 'net profit' in rows_dict:
                np_key = 'net profit +' if 'net profit +' in rows_dict else 'net profit'
                np_row = rows_dict[np_key]
                np_vals = [_parse_num(np_row.iloc[i]) for i in range(-4, 0) if i + len(np_row) >= 0]
                np_vals = [n for n in np_vals if n != 0]
                if len(np_vals) >= 2:
                    result['profit_qoq_growth'] = round((np_vals[-1] - np_vals[-2]) / abs(np_vals[-2]) * 100, 1) if np_vals[-2] != 0 else 0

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
            if result.get('sales_growth_ttm', 0) > 15:
                score += 1  # Sales growing > 15%
            if result.get('profit_growth_ttm', 0) > 15:
                score += 1  # Profit growing > 15%
            if result.get('opm_expanding'):
                score += 1  # Operating leverage
            if result.get('roe_improving') or result.get('roe_latest', 0) > 15:
                score += 1  # Good RoE
            if result.get('roe_latest', 0) > 20 and result.get('sales_growth_ttm', 0) > 20:
                score += 1  # Exceptional: high RoE + high growth

            result['fundamental_score'] = score
            return result

        except Exception as e:
            logger.debug(f"{symbol}: {suffix} failed - {e}")
            continue

    return None


def main():
    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()

    # Get symbols from Supabase
    r = sb.table('daily_candles').select('symbol').order('symbol').limit(5000).execute()
    symbols = sorted({row['symbol'] for row in r.data}) if r.data else []
    logger.info("Fetching Screener data for %d symbols", len(symbols))

    all_rows = []
    with httpx.Client(headers=HEADERS, timeout=15) as client:
        for i, sym in enumerate(symbols):
            try:
                data = fetch_screener(sym, client)
                if data:
                    all_rows.append(data)
            except Exception:
                pass

            if (i + 1) % 100 == 0:
                logger.info("Progress: %d/%d (%d found)", i + 1, len(symbols), len(all_rows))
                time.sleep(1)  # Rate limit

            # Small delay between requests
            if (i + 1) % 10 == 0:
                time.sleep(0.5)

    # Upsert to Supabase — merge with existing fundamentals (Yahoo Finance data)
    for i in range(0, len(all_rows), 100):
        chunk = all_rows[i:i + 100]
        sb.table('fundamentals').upsert(chunk, on_conflict='symbol').execute()

    logger.info("Done: %d fundamentals stored", len(all_rows))


if __name__ == "__main__":
    main()
