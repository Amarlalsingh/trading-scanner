#!/usr/bin/env python3
"""Refresh signal outcomes: check if OPEN signals hit target, SL, or expired.

Runs daily after scanner. For each OPEN signal in signal_history:
- Fetch price data after detected_on
- If high >= target_price → TARGET_HIT
- If low <= stop_loss → STOPPED_OUT
- If > 30 days old → EXPIRED (record return at day 30)
- Otherwise stays OPEN
"""
import os
import sys
import logging
import pandas as pd
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

from app.supabase_client import get_supabase_client
from app.ingest import EOD2_DAILY_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("outcomes")

MAX_HOLD_DAYS = 30

HOLD_DAYS = {
    'Bull Flag': 15, 'Bear Flag': 15,
    'Cup & Handle': 60, 'Descending Trendline': 30, 'Ascending Trendline': 30,
    '52W Breakout': 45, 'Head & Shoulders': 45, 'Inverse Head & Shoulders': 45,
    'Double Top': 30, 'Double Bottom': 30,
}

def _get_hold_days(pattern: str) -> int:
    base = pattern.replace(' (W)', '')
    if base.startswith('Surfer'): return 20
    return HOLD_DAYS.get(base, MAX_HOLD_DAYS)


def _read_prices(symbol: str) -> pd.DataFrame:
    """Read daily prices from EOD2 CSV."""
    daily_dir = os.path.abspath(EOD2_DAILY_DIR)
    for name in [f"{symbol.lower()}.csv", f"{symbol}.csv"]:
        path = os.path.join(daily_dir, name)
        if os.path.isfile(path):
            df = pd.read_csv(path)
            df.columns = [c.strip().lower() for c in df.columns]
            df['date'] = pd.to_datetime(df['date'])
            return df.sort_values('date').reset_index(drop=True)
    return pd.DataFrame()


def refresh_outcomes():
    from app.signal_store import load_signals, save_signals

    all_signals = load_signals()
    open_signals = [s for s in all_signals if s.get('outcome', 'OPEN') == 'OPEN']

    if not open_signals:
        logger.info("No open signals to check")
        _export_track_record_from_list(all_signals)
        return

    logger.info("Checking %d open signals", len(open_signals))

    # Group by symbol to avoid re-reading CSVs
    from collections import defaultdict
    by_symbol = defaultdict(list)
    for s in open_signals:
        by_symbol[s['symbol']].append(s)

    updates = []
    today = date.today()

    for symbol, signals in by_symbol.items():
        df = _read_prices(symbol)
        if df.empty:
            continue

        for sig in signals:
            detected = pd.to_datetime(sig['detected_on']).date() if sig.get('detected_on') else None
            if not detected:
                continue

            entry = sig.get('buy_price')
            target = sig.get('target_price')
            sl = sig.get('stop_loss')
            # Use price direction to determine trade direction (fixes surfer EXIT signals)
            is_buy = (target > entry) if (target and entry) else (sig.get('signal_type') == 'BUY')

            if not entry or entry <= 0:
                continue

            # Get price data after detection
            after = df[df['date'].dt.date > detected]
            if after.empty:
                continue

            days_held = (today - detected).days
            hold_days = _get_hold_days(sig.get('pattern', ''))
            outcome = None
            outcome_date = None
            actual_return = None

            # Check day by day in order
            for _, row in after.iterrows():
                row_date = row['date'].date()

                if is_buy:
                    # BUY: target hit if high >= target, SL hit if low <= SL
                    if target and row['high'] >= target:
                        outcome = 'TARGET_HIT'
                        actual_return = round((target - entry) / entry * 100, 1)
                        outcome_date = row_date.isoformat()
                        break
                    if sl and row['low'] <= sl:
                        outcome = 'STOPPED_OUT'
                        actual_return = round((sl - entry) / entry * 100, 1)
                        outcome_date = row_date.isoformat()
                        break
                else:
                    # SELL: target hit if low <= target, SL hit if high >= SL
                    if target and row['low'] <= target:
                        outcome = 'TARGET_HIT'
                        actual_return = round((entry - target) / entry * 100, 1)
                        outcome_date = row_date.isoformat()
                        break
                    if sl and row['high'] >= sl:
                        outcome = 'STOPPED_OUT'
                        actual_return = round((entry - sl) / entry * -100, 1)
                        outcome_date = row_date.isoformat()
                        break

            # Expired check
            if not outcome and days_held > hold_days:
                outcome = 'EXPIRED'
                # Use close at day 30 (or latest available)
                cutoff = detected + timedelta(days=hold_days)
                at_expiry = after[after['date'].dt.date <= cutoff]
                if not at_expiry.empty:
                    exit_price = float(at_expiry['close'].iloc[-1])
                    if is_buy:
                        actual_return = round((exit_price - entry) / entry * 100, 1)
                    else:
                        actual_return = round((entry - exit_price) / entry * 100, 1)
                    outcome_date = at_expiry['date'].iloc[-1].date().isoformat()

            if outcome:
                updates.append({
                    'symbol': sig['symbol'],
                    'pattern': sig['pattern'],
                    'detected_on': sig['detected_on'],
                    'outcome': outcome,
                    'actual_return_pct': actual_return,
                    'outcome_date': outcome_date,
                })

    # Apply updates to in-memory signals and save to R2
    if updates:
        update_map = {}
        for u in updates:
            # Key by symbol+pattern+detected_on since we no longer have DB ids
            key = (u.get('symbol'), u.get('pattern'), u.get('detected_on'))
            update_map[key] = u

        for s in all_signals:
            key = (s.get('symbol'), s.get('pattern'), s.get('detected_on'))
            if key in update_map:
                u = update_map[key]
                s['outcome'] = u['outcome']
                s['actual_return_pct'] = u['actual_return_pct']
                s['outcome_date'] = u['outcome_date']

        save_signals(all_signals)
        logger.info("Updated %d signal outcomes", len(updates))
    else:
        logger.info("No outcome changes")

    _export_track_record_from_list(all_signals)


def _export_track_record_from_list(all_signals):
    """Export track record JSON to R2 CDN from in-memory signal list."""
    import json
    import tempfile

    if not all_signals:
        return

    # Compute stats
    closed = [s for s in all_signals if s.get('outcome') in ('TARGET_HIT', 'STOPPED_OUT')]
    wins = [s for s in closed if s['outcome'] == 'TARGET_HIT']
    losses = [s for s in closed if s['outcome'] == 'STOPPED_OUT']
    expired = [s for s in closed if s['outcome'] == 'EXPIRED']
    open_count = sum(1 for s in all_signals if s.get('outcome') == 'OPEN')

    returns = [s['actual_return_pct'] for s in closed if s.get('actual_return_pct') is not None]
    avg_return = round(sum(returns) / len(returns), 1) if returns else 0
    win_returns = [s['actual_return_pct'] for s in wins if s.get('actual_return_pct') is not None]
    loss_returns = [s['actual_return_pct'] for s in losses if s.get('actual_return_pct') is not None]

    # Per-pattern stats
    from collections import defaultdict
    by_pattern = defaultdict(lambda: {'total': 0, 'wins': 0, 'losses': 0, 'expired': 0, 'returns': []})
    for s in closed:
        p = s.get('pattern', 'Unknown')
        # Normalize weekly variants
        if p.endswith(' (W)'):
            p = p[:-4]
        bp = by_pattern[p]
        bp['total'] += 1
        if s['outcome'] == 'TARGET_HIT':
            bp['wins'] += 1
        elif s['outcome'] == 'STOPPED_OUT':
            bp['losses'] += 1
        else:
            bp['expired'] += 1
        if s.get('actual_return_pct') is not None:
            bp['returns'].append(s['actual_return_pct'])

    pattern_stats = {}
    for p, bp in by_pattern.items():
        pattern_stats[p] = {
            'total': bp['total'],
            'wins': bp['wins'],
            'losses': bp['losses'],
            'expired': bp['expired'],
            'win_rate': round(bp['wins'] / bp['total'] * 100) if bp['total'] else 0,
            'avg_return': round(sum(bp['returns']) / len(bp['returns']), 1) if bp['returns'] else 0,
        }

    track_record = {
        'summary': {
            'total_signals': len(all_signals),
            'closed': len(closed),
            'open': open_count,
            'wins': len(wins),
            'losses': len(losses),
            'expired': len(expired),
            'win_rate': round(len(wins) / len(closed) * 100) if closed else 0,
            'avg_return': avg_return,
            'avg_win': round(sum(win_returns) / len(win_returns), 1) if win_returns else 0,
            'avg_loss': round(sum(loss_returns) / len(loss_returns), 1) if loss_returns else 0,
        },
        'by_pattern': pattern_stats,
        'signals': [{
            'symbol': s['symbol'],
            'pattern': s['pattern'],
            'signal_type': s['signal_type'],
            'detected_on': s['detected_on'],
            'buy_price': s.get('buy_price'),
            'stop_loss': s.get('stop_loss'),
            'target_price': s.get('target_price'),
            'risk_reward': s.get('risk_reward'),
            'confidence': s.get('confidence'),
            'status': s.get('status'),
            'outcome': s.get('outcome', 'OPEN'),
            'actual_return_pct': s.get('actual_return_pct'),
            'outcome_date': s.get('outcome_date'),
        } for s in (
            # Closed signals first (most interesting), then recent open ones
            [s for s in all_signals if s.get('outcome') and s['outcome'] != 'OPEN'][:1500] +
            [s for s in all_signals if s.get('outcome') == 'OPEN'][:500]
        )],
    }

    try:
        from app.r2_storage import get_r2_client, BUCKET, ACCESS_KEY
        if not ACCESS_KEY:
            return
        client = get_r2_client()
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump(track_record, f, default=str)
            f.flush()
            client.upload_file(f.name, BUCKET, 'api/track_record.json',
                ExtraArgs={'ContentType': 'application/json', 'CacheControl': 'public, max-age=300'})
            os.unlink(f.name)
        logger.info("Track record exported: %d signals, %d%% win rate",
                     len(all_signals), track_record['summary']['win_rate'])
    except Exception:
        logger.exception("Track record export failed")


if __name__ == "__main__":
    refresh_outcomes()
