#!/usr/bin/env python3
"""Send weekly digest to Telegram. Run on Saturday mornings."""
import os, sys, logging
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path: sys.path.insert(0, ROOT)
from dotenv import load_dotenv; load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("weekly_digest")


def main():
    from app.supabase_client import get_supabase_client
    sb = get_supabase_client()

    today = date.today()
    week_ago = (today - timedelta(days=7)).isoformat()
    today_str = today.isoformat()

    # Signals this week
    r = sb.table('signals').select('symbol, signal_type, pattern, confidence, drawing').gte('detected_on', week_ago).execute()
    signals = r.data or []
    breakouts = [s for s in signals if (s.get('drawing') or {}).get('status') in ('BREAKOUT', 'BREAKOUT_WEAK', '52W_BREAKOUT')]
    breakdowns = [s for s in signals if s.get('signal_type') == 'SELL']

    # Resolved this week
    from app.signal_store import load_signals
    all_history = load_signals()
    resolved = [s for s in all_history if s.get('outcome') and s['outcome'] != 'OPEN'
                and s.get('outcome_date') and s['outcome_date'] >= week_ago and s['outcome_date'] <= today_str]
    wins = [s for s in resolved if s['outcome'] == 'TARGET_HIT']
    losses = [s for s in resolved if s['outcome'] == 'STOPPED_OUT']

    # Best signal
    best = None
    if wins:
        best_sig = max(wins, key=lambda s: s.get('actual_return_pct', 0))
        best = {'symbol': best_sig['symbol'], 'pattern': best_sig['pattern'], 'return': f"+{best_sig['actual_return_pct']}"}

    # Regime
    regime = None
    try:
        mr = sb.table('market_cache').select('data').eq('sector', '_breadth').limit(1).execute()
        if mr.data:
            b = mr.data[0]['data']
            hl, p50 = b.get('hl_ratio', 0), b.get('above_50_pct', 0)
            regime = 'STRONG' if hl >= 2 and p50 >= 55 else 'HEALTHY' if hl >= 1 and p50 >= 45 else 'MIXED' if p50 >= 35 else 'WEAK'
    except Exception:
        pass

    from app.telegram import send_weekly_digest
    ok = send_weekly_digest({
        'total': len(signals),
        'breakouts': len(breakouts),
        'breakdowns': len(breakdowns),
        'resolved': {'wins': len(wins), 'losses': len(losses)},
        'best': best,
        'regime': regime,
    })
    logger.info("Weekly digest: %s", "sent" if ok else "failed/skipped")


if __name__ == "__main__":
    main()
