#!/usr/bin/env python3
"""Fetch historical result dates from BSE, compute price reactions, store in Supabase.

Runs once after result calendar refresh. Stores result_history per symbol so we
don't re-fetch BSE announcements every day.

Table: result_history (symbol TEXT PK, data JSONB, updated_at TIMESTAMPTZ)
"""
import logging
import os
import sys
import tempfile
from datetime import datetime, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("result_history")


def fetch_result_dates(symbol: str) -> list[tuple[str, bool]]:
    """Past result announcements from BSE as (date, came out after the 3:30 pm close), newest first."""
    from bse import BSE
    b = BSE(tempfile.gettempdir())
    try:
        code = b.getScripCode(symbol)
    except Exception:
        return []
    if not code:
        return []

    found = {}
    for months_back in range(0, 30, 3):
        from_date = datetime.now() - timedelta(days=30 * (months_back + 3))
        to_date = datetime.now() - timedelta(days=30 * months_back)
        try:
            res = b.announcements(from_date=from_date, to_date=to_date, scripcode=str(code))
            for a in res.get('Table', []):
                sub = a.get('NEWSSUB', '').lower()
                # Match "Board Meeting Outcome" + "financial result" — this is the actual result date
                if 'financial result' in sub and ('outcome' in sub or ('audited' in sub and 'intimation' not in sub)):
                    ts = a.get('DT_TM') or ''
                    if ts[:10]:
                        # several filings can carry the same results; the first one is when the market learned them
                        found[ts[:10]] = min(found.get(ts[:10], ts), ts)
        except Exception:
            continue

    b.exit()
    return [(d, found[d][11:16] >= "15:30") for d in sorted(found, reverse=True)][:8]  # last 8 quarters max


def compute_reactions(symbol: str, result_dates: list[tuple[str, bool]]) -> list[dict]:
    """Price move on the first session that could react: the result day, or the next one if it came after the close."""
    import pandas as pd
    from app.supabase_client import get_candles_for_symbol

    candles = get_candles_for_symbol(symbol, days=500)
    if not candles:
        return []

    df = pd.DataFrame(candles)
    df['date'] = df['ts'].astype(str).str[:10]
    df = df.sort_values('date').reset_index(drop=True)

    reactions = []
    for rd, after_close in result_dates:
        match = df[df['date'] > rd if after_close else df['date'] >= rd].head(1)
        if match.empty:
            continue
        idx = match.index[0]
        if idx == 0:
            continue

        close_before = float(df.loc[idx - 1, 'close'])
        close_on = float(df.loc[idx, 'close'])
        change = round((close_on - close_before) / close_before * 100, 1)

        avg_vol = float(df.loc[max(0, idx - 20):idx - 1, 'volume'].mean())
        vol_ratio = round(float(df.loc[idx, 'volume']) / avg_vol, 1) if avg_vol > 0 else 0

        reactions.append({
            'date': rd,
            'change_pct': change,
            'vol_ratio': vol_ratio,
            'week_after': round((float(df.loc[min(idx + 5, len(df) - 1), 'close']) - close_before) / close_before * 100, 1) if idx + 5 < len(df) else None,
        })

    return reactions


def get_quarterly_trend(symbol: str) -> list[dict]:
    """Get last 4 quarters revenue/profit from Screener.in data in fundamentals table."""
    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()

    r = sb.table('fundamentals').select('sales_qoq_growth, profit_qoq_growth, opm_latest, opm_expanding, sales_growth_ttm, profit_growth_ttm').eq('symbol', symbol).limit(1).execute()
    if not r.data:
        return []
    return r.data[0]


def main():
    from app.supabase_client import get_supabase_client
    import time

    sb = get_supabase_client()

    # Get symbols from result_calendar (upcoming results)
    cal = sb.table('result_calendar').select('symbol').order('meeting_date', desc=True).limit(1000).execute()
    symbols = list(set(r['symbol'] for r in (cal.data or [])))

    # Also add watchlist symbols
    wl = sb.table('watchlist').select('symbol').execute()
    wl_syms = [r['symbol'] for r in (wl.data or [])]
    symbols = list(set(symbols + wl_syms))

    # Check which symbols already have fresh data (updated in last 7 days)
    existing = {}
    try:
        r = sb.table('result_history').select('symbol, updated_at').execute()
        for row in (r.data or []):
            existing[row['symbol']] = row.get('updated_at', '')
    except Exception:
        pass

    cutoff = (datetime.now() - timedelta(days=7)).isoformat()
    to_fetch = [s for s in symbols if existing.get(s, '') < cutoff]
    logger.info("Result history: %d symbols total, %d need refresh", len(symbols), len(to_fetch))

    for i, symbol in enumerate(to_fetch):
        try:
            result_dates = fetch_result_dates(symbol)
            if not result_dates:
                continue

            reactions = compute_reactions(symbol, result_dates)
            quarterly = get_quarterly_trend(symbol)

            # Compute summary stats
            changes = [r['change_pct'] for r in reactions]
            avg_move = round(sum(abs(c) for c in changes) / len(changes), 1) if changes else 0
            up_count = sum(1 for c in changes if c > 0)
            bias = 'bullish' if up_count > len(changes) / 2 else 'bearish' if up_count < len(changes) / 2 else 'neutral'

            data = {
                'reactions': reactions,
                'avg_move': avg_move,
                'bias': bias,
                'up_ratio': f"{up_count}/{len(changes)}",
                'quarterly': quarterly,
            }

            sb.table('result_history').upsert({
                'symbol': symbol,
                'data': data,
            }, on_conflict='symbol').execute()

            if (i + 1) % 10 == 0:
                logger.info("Progress: %d/%d", i + 1, len(to_fetch))

            time.sleep(0.5)  # BSE rate limit

        except Exception:
            logger.exception("Failed: %s", symbol)

    logger.info("Done: %d symbols processed", len(to_fetch))


if __name__ == "__main__":
    main()
