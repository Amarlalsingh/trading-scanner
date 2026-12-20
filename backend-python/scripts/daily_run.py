#!/usr/bin/env python3
"""Daily runner — single entry point for all daily data operations.

Pipeline:
  1.  Sync EOD2            — fetch latest NSE price data
  2.  Ingest stocks        — split-adjusted CSVs → R2
  3.  Ingest indices       — Supabase + R2
  4.  Refresh prices       — today/yesterday close in DB
  5.  Refresh market       — sector performance + relative strength
  5a. Refresh futures OI   — NSE derivatives OI into Supabase
  5b. Market breadth       — % above SMA, 52W highs/lows
  5c. Full-universe RS     — top 50 stocks by relative strength
  5d. F&O picks            — ranked F&O setups → R2 + Telegram (scripts/fno_picks.py)
  6.  Run scanner          — detect patterns, S/R levels, signals
  7.  Export to CDN        — JSON snapshots for frontend (R2)
  8.  Refresh outcomes     — update track record (target hit / SL hit)
  9.  Notifications        — Telegram alerts + Twitter posts
  10. WhatsApp digest      — legacy personal digest (optional)

Usage:
  python scripts/daily_run.py
  python scripts/daily_run.py --skip-eod2-sync --force
  python scripts/daily_run.py --symbols RELIANCE TCS --limit 2
"""
import argparse
import logging
import os
import sys
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

from app.supabase_client import get_supabase_client
from app.trading_universe import get_derivatives_universe

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("daily_run")


# ── Step 4 ────────────────────────────────────────────────────────────────────

def refresh_prices(adjusted_data: dict) -> None:
    """Store today's and previous close in the prices table."""
    sb = get_supabase_client()
    rows = []
    for symbol, df in adjusted_data.items():
        if len(df) < 1:
            continue
        df = df.sort_values('date')
        rows.append({
            'symbol':     symbol,
            'close':      float(df['close'].iloc[-1]),
            'prev_close': float(df['close'].iloc[-2]) if len(df) >= 2 else float(df['close'].iloc[-1]),
            'ts':         str(df['date'].iloc[-1]),
        })
    for i in range(0, len(rows), 500):
        sb.table('prices').upsert(rows[i:i + 500], on_conflict='symbol').execute()
    logger.info("Prices: %d stocks updated", len(rows))


# ── Step 5 ────────────────────────────────────────────────────────────────────

def refresh_market() -> None:
    """Compute sector performance + relative strength and store in market_cache."""
    from app.market_data import get_sector_performance, get_relative_strength
    sb = get_supabase_client()

    sectors = get_sector_performance()
    if sectors:
        sb.table('market_cache').upsert(
            [{'sector': s['sector'], 'data': s} for s in sectors],
            on_conflict='sector',
        ).execute()
        logger.info("Market: %d sectors stored", len(sectors))

    wl = sb.table('watchlist').select('symbol').execute()
    symbols = [r['symbol'] for r in (wl.data or [])]
    if symbols:
        strength = get_relative_strength(symbols)
        for s in strength:
            s['_type'] = 'strength'
        sb.table('market_cache').upsert(
            [{'sector': f"_rs_{s['symbol']}", 'data': s} for s in strength],
            on_conflict='sector',
        ).execute()
        logger.info("Market: %d RS entries stored", len(strength))


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Daily ingest + scan pipeline")
    parser.add_argument("--limit",           type=int,  help="Limit number of stocks to process")
    parser.add_argument("--symbols",         nargs="+", help="Process specific symbols only")
    parser.add_argument("--universe",        choices=["all", "derivatives"], default="all",
                        help="Restrict processing to a named universe")
    parser.add_argument("--skip-eod2-sync",  action="store_true", help="Skip EOD2 data sync")
    parser.add_argument("--skip-scanner",    action="store_true", help="Skip pattern scanner")
    parser.add_argument("--force",           action="store_true", help="Skip staleness check")
    args = parser.parse_args()
    # Weekdays run --universe derivatives (F&O stocks only, ~6-8 min); the Saturday run is the full
    # universe and also catches every stock up, since EOD2 data always holds the complete history.
    full = args.universe == "all" and not args.symbols and not args.limit

    # ── Step 1: Sync EOD2 ────────────────────────────────────────────────────
    from scripts.sync import run_eod2_sync
    if not args.skip_eod2_sync:
        run_eod2_sync()

    # Guard: skip if EOD2 data is stale (> 3 days old) unless --force
    from app.ingest import EOD2_DAILY_DIR
    import pandas as pd
    eod2_file = os.path.join(os.path.abspath(EOD2_DAILY_DIR), "bse.csv")
    if os.path.isfile(eod2_file):
        last_date = pd.to_datetime(pd.read_csv(eod2_file, usecols=[0]).iloc[-1, 0]).date()
        cutoff = date.today() - timedelta(days=3)
        if last_date < cutoff and not args.force:
            logger.warning("EOD2 data is stale (%s) — running CDN export only", last_date)
            from scripts.export_cdn import export_all
            export_all(get_supabase_client(), symbols=None if full else get_derivatives_universe())
            return
        logger.info("EOD2 data: %s", last_date)

        # Skip if today's data was already processed
        if not args.force:
            sb = get_supabase_client()
            r = sb.table('prices').select('ts').order('ts', desc=True).limit(1).execute()
            if r.data and r.data[0]['ts'] == str(last_date):
                logger.info("Already processed %s — skipping (use --force to override)", last_date)
                return

    # ── Step 2: Ingest stocks → R2 ───────────────────────────────────────────
    from app.ingest import ingest_daily_data
    selected_symbols = args.symbols
    if args.universe == "derivatives" and not selected_symbols:
        selected_symbols = get_derivatives_universe()
    adjusted_data = ingest_daily_data(symbols=selected_symbols, limit=args.limit)

    # ── Step 3: Ingest indices ────────────────────────────────────────────────
    from scripts.refresh_indices import refresh_indices
    refresh_indices()

    # ── Step 4: Refresh prices ────────────────────────────────────────────────
    if adjusted_data:
        refresh_prices(adjusted_data)

    # ── Step 5: Sector performance + RS ──────────────────────────────────────
    refresh_market()

    # ── Step 5a: Futures OI ──────────────────────────────────────────────────
    try:
        from scripts.refresh_fo_open_interest import refresh_fo_open_interest
        oi_symbols = selected_symbols or get_derivatives_universe()
        oi_rows = refresh_fo_open_interest(report_date=last_date if 'last_date' in locals() else None, symbols=oi_symbols)
        logger.info("Futures OI: %d rows stored", oi_rows)
    except Exception:
        logger.exception("Futures OI refresh failed")

    # ── Step 5b: Market breadth (full universe only) ──────────────────────────
    if adjusted_data and full:
        try:
            from app.market_data import compute_market_breadth
            # Fetch mcaps for segmented breadth
            mcap_map = {}
            try:
                r = get_supabase_client().table('fundamentals').select('symbol,market_cap').execute()
                mcap_map = {row['symbol']: row.get('market_cap') for row in (r.data or []) if row.get('market_cap')}
            except Exception:
                pass
            breadth = compute_market_breadth(adjusted_data, mcaps=mcap_map)
            if breadth:
                sb = get_supabase_client()
                today_iso = date.today().isoformat()
                breadth['date'] = today_iso
                sb.table('market_cache').upsert({'sector': '_breadth',            'data': breadth}, on_conflict='sector').execute()
                sb.table('market_cache').upsert({'sector': f"_breadth_{today_iso}", 'data': breadth}, on_conflict='sector').execute()
                logger.info("Breadth: %d%% >200SMA, %d%% >50SMA, %d highs / %d lows",
                            breadth['above_200_pct'], breadth['above_50_pct'],
                            breadth['new_52w_highs'], breadth['new_52w_lows'])
        except Exception:
            logger.exception("Breadth computation failed")

    # ── Step 5b2: FII/DII flows ──────────────────────────────────────────────
    try:
        from app.market_data import fetch_fii_dii
        fii_dii = fetch_fii_dii()
        if fii_dii:
            sb = get_supabase_client()
            sb.table('market_cache').upsert({'sector': '_fii_dii', 'data': fii_dii}, on_conflict='sector').execute()
            today = fii_dii[0] if fii_dii else {}
            logger.info("FII/DII: FII net %.0f cr, DII net %.0f cr", today.get('fii_net', 0), today.get('dii_net', 0))
    except Exception:
        logger.exception("FII/DII fetch failed")

    # ── Step 5c: Full-universe RS top 50 (full universe only) ─────────────────
    if adjusted_data and full:
        try:
            from app.market_data import compute_full_universe_rs
            top_rs, sector_rs = compute_full_universe_rs(adjusted_data, top_n=50)
            if top_rs:
                sb = get_supabase_client()
                sb.table('market_cache').upsert({'sector': '_top_rs', 'data': top_rs}, on_conflict='sector').execute()
                rows = [{'sector': f'_sector_rs_{sec}', 'data': stocks} for sec, stocks in sector_rs.items()]
                for i in range(0, len(rows), 500):
                    sb.table('market_cache').upsert(rows[i:i + 500], on_conflict='sector').execute()
                logger.info("RS: top %d stocks, %d sectors stored", len(top_rs), len(sector_rs))
        except Exception:
            logger.exception("Full-universe RS failed")

    # ── Step 5d: F&O picks (rank setups → R2 JSON + Telegram once per date) ──
    # Runs before the slow scanner/CDN steps so the picks go out quickly.
    if adjusted_data:
        try:
            from scripts.fno_picks import run_from_frames
            run_from_frames(adjusted_data)
        except Exception:
            logger.exception("F&O picks failed")

    if args.skip_scanner:
        return

    # ── Step 6: Run scanner ───────────────────────────────────────────────────
    from app.scanner import scan_symbol_pure, flush_batches, _signal_batch, _signal_history_batch, _sr_batch, _delete_symbols
    from concurrent.futures import ProcessPoolExecutor, as_completed
    import multiprocessing

    workers = min(multiprocessing.cpu_count(), 4)
    ok, failed = 0, 0

    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(scan_symbol_pure, sym, df): sym for sym, df in adjusted_data.items()}
        for future in as_completed(futures):
            sym = futures[future]
            try:
                result = future.result()
                if result is None:
                    ok += 1
                    continue
                _delete_symbols.add(result['symbol'])
                for sig in result.get('signals', []):
                    _signal_batch.append(sig)
                    _signal_history_batch.append({
                        'symbol':      sig['symbol'],
                        'pattern':     sig['pattern'],
                        'signal_type': sig['signal_type'],
                        'detected_on': sig['detected_on'],
                        'confidence':  sig.get('confidence'),
                        'buy_price':   sig.get('buy_price'),
                        'stop_loss':   sig.get('stop_loss'),
                        'target_price':sig.get('target_price'),
                        'risk_reward': sig.get('risk_reward'),
                        'status':      sig.get('drawing', {}).get('status'),
                    })
                if sr := result.get('sr'):
                    _sr_batch.append(sr)
                if result.get('signals'):
                    logger.debug("  %s: %d signals", sym, len(result['signals']))
                ok += 1
            except Exception:
                logger.exception("Scanner failed: %s", sym)
                failed += 1

    logger.info("Scanner: %d ok, %d failed", ok, failed)
    flush_batches()
    logger.info("Scanner: batched writes flushed")

    # ── Step 7: Export to CDN ─────────────────────────────────────────────────
    from scripts.export_cdn import export_all
    export_all(get_supabase_client(), symbols=None if full else (selected_symbols or get_derivatives_universe()))

    # ── Step 8: Refresh signal outcomes (track record) ────────────────────────
    try:
        from scripts.refresh_signal_outcomes import refresh_outcomes
        refresh_outcomes()
    except Exception:
        logger.exception("Signal outcome refresh failed")

    # ── Step 9: Notifications (Telegram + Twitter) ────────────────────────────
    try:
        sb = get_supabase_client()
        today_iso = date.today().isoformat()
        r = sb.table('signals').select('*').eq('detected_on', today_iso).order('confidence', desc=True).limit(30).execute()
        today_signals = r.data or []

        from scripts.notify_daily import send_all
        send_all(today_signals, adjusted_data, sb)
    except Exception:
        logger.exception("Notifications failed")

    # ── Step 10: WhatsApp digest (legacy) ─────────────────────────────────────
    try:
        sb = get_supabase_client()
        today_iso = date.today().isoformat()
        r = sb.table('signals').select('*').eq('detected_on', today_iso).order('confidence', desc=True).limit(20).execute()
        signals = r.data or []

        wl = sb.table('watchlist').select('symbol').execute()
        wl_symbols = [row['symbol'] for row in (wl.data or [])]
        news = {}
        if wl_symbols:
            from app.news import fetch_news_for_symbols
            news = fetch_news_for_symbols(wl_symbols)

        from app.notify import send_daily_digest
        if send_daily_digest(signals, news):
            logger.info("WhatsApp: digest sent")
        else:
            logger.info("WhatsApp: skipped (not configured or no data)")
    except Exception:
        logger.exception("WhatsApp digest failed")


if __name__ == "__main__":
    main()
