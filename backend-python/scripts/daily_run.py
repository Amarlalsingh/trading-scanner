#!/usr/bin/env python3
"""Daily runner: single entry point for all daily data operations.

Flow:
  1. Sync EOD2 (fetch latest NSE data)
  2. Ingest stocks → R2 (split-adjusted CSVs)
  3. Ingest indices → Supabase + R2
  4. Refresh prices table (today/yesterday close)
  5. Refresh market data (sector performance, relative strength)
  6. Run scanner (patterns, S/R, signals)
  7. Send WhatsApp digest
"""
import argparse
import asyncio
import logging
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

from app.supabase_client import get_supabase_client

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("daily_run")


def refresh_prices(adjusted_data: dict):
    """Store today's close + prev close in prices table using adjusted data."""
    sb = get_supabase_client()
    rows = []
    for symbol, df in adjusted_data.items():
        if len(df) < 1:
            continue
        df = df.sort_values('date')
        close = float(df['close'].iloc[-1])
        prev_close = float(df['close'].iloc[-2]) if len(df) >= 2 else close
        ts = str(df['date'].iloc[-1])
        rows.append({'symbol': symbol, 'close': close, 'prev_close': prev_close, 'ts': ts})

    if rows:
        for i in range(0, len(rows), 500):
            sb.table('prices').upsert(rows[i:i+500], on_conflict='symbol').execute()
        logger.info("Prices: %d stocks updated", len(rows))


def refresh_market():
    """Compute sector performance + relative strength, store in market_cache."""
    from app.market_data import get_sector_performance, get_relative_strength
    sb = get_supabase_client()

    # Sector performance (reads from indices table)
    sectors = get_sector_performance()
    if sectors:
        rows = [{'sector': s['sector'], 'data': s} for s in sectors]
        sb.table('market_cache').upsert(rows, on_conflict='sector').execute()
        logger.info("Sectors: %d stored", len(sectors))

    # Relative strength for watchlist + any stocks with signals
    wl = sb.table('watchlist').select('symbol').execute()
    symbols = [r['symbol'] for r in wl.data] if wl.data else []
    if symbols:
        strength = get_relative_strength(symbols)
        for s in strength:
            s['_type'] = 'strength'
        rows = [{'sector': f"_rs_{s['symbol']}", 'data': s} for s in strength]
        sb.table('market_cache').upsert(rows, on_conflict='sector').execute()
        logger.info("Strength: %d entries stored", len(strength))


def export_json_to_r2():
    """Export shared data as JSON files to R2 CDN.
    All files are overwritten daily — history is handled elsewhere:
    - Price history: candle CSVs on R2
    - Signal history: signal_history table
    - Breadth history: _breadth_DATE rows included in market.json
    """
    import json, tempfile
    from app.r2_storage import get_r2_client, BUCKET, ACCESS_KEY
    if not ACCESS_KEY:
        logger.warning("R2 not configured, skipping JSON export")
        return

    sb = get_supabase_client()
    client = get_r2_client()

    def fetch_all(table: str, select: str = '*', order: str = None):
        """Paginate through all rows — Supabase limits to 1000 per request."""
        all_rows = []
        PAGE = 1000
        offset = 0
        while True:
            q = sb.table(table).select(select).range(offset, offset + PAGE)
            if order:
                q = q.order(order)
            r = q.execute()
            batch = r.data or []
            all_rows.extend(batch)
            if len(batch) < PAGE:
                break
            offset += PAGE
        return all_rows

    def upload_json(key: str, data):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump(data, f, default=str)
            f.flush()
            client.upload_file(f.name, BUCKET, key,
                ExtraArgs={'ContentType': 'application/json', 'CacheControl': 'public, max-age=300'})
            os.unlink(f.name)

    try:
        # prices.json — all stock prices
        rows = fetch_all('prices')
        upload_json('api/prices.json', rows)
        logger.info("R2 JSON: prices.json (%d rows)", len(rows))

        # signals.json — all active signals
        rows = fetch_all('signals')
        upload_json('api/signals.json', rows)
        logger.info("R2 JSON: signals.json (%d rows)", len(rows))

        # fundamentals.json — all fundamentals
        rows = fetch_all('fundamentals')
        upload_json('api/fundamentals.json', rows)
        logger.info("R2 JSON: fundamentals.json (%d rows)", len(rows))

        # market.json — sectors, RS, breadth (exclude _sr_ rows)
        all_market = fetch_all('market_cache', select='sector, data')
        market_rows = [row for row in all_market if not row['sector'].startswith('_sr_')]
        upload_json('api/market.json', market_rows)
        logger.info("R2 JSON: market.json (%d rows)", len(market_rows))

        # results.json — result calendar
        rows = fetch_all('result_calendar', order='meeting_date')
        upload_json('api/results.json', rows)
        logger.info("R2 JSON: results.json (%d rows)", len(rows))

        # result_history.json — historical result-day reactions
        try:
            rows = fetch_all('result_history')
            rh_data = {row['symbol']: row['data'] for row in rows if row.get('data')}
            upload_json('api/result_history.json', rh_data)
            logger.info("R2 JSON: result_history.json (%d symbols)", len(rh_data))
        except Exception:
            logger.debug("result_history table may not exist yet")

        # concall_guidance.json — LLM-extracted concall guidance
        try:
            rows = fetch_all('concall_guidance')
            cg = {}
            for row in rows:
                cg.setdefault(row['symbol'], []).append({
                    'quarter': row['quarter'], 'guidance': row.get('guidance', []),
                    'actuals': row.get('actuals', []), 'highlights': row.get('highlights', []),
                    'risks': row.get('risks', []), 'tone': row.get('tone', 'neutral'),
                    'tone_reasoning': row.get('tone_reasoning', ''),
                    'prev_guidance_met': row.get('prev_guidance_met', []),
                    'key_quote': row.get('key_quote', ''),
                    'analyst_concerns': row.get('analyst_concerns', []),
                    'transcript_url': row.get('transcript_url', ''),
                })
            upload_json('api/concall_guidance.json', cg)
            logger.info("R2 JSON: concall_guidance.json (%d symbols)", len(cg))
        except Exception:
            logger.debug("concall_guidance table may not exist yet")

        # sr.json — support/resistance keyed by symbol
        sr_rows = [row for row in all_market if row['sector'].startswith('_sr_')]
        sr_data = {row['sector'].replace('_sr_', ''): row['data'] for row in sr_rows}
        upload_json('api/sr.json', sr_data)
        logger.info("R2 JSON: sr.json (%d symbols)", len(sr_data))

        # Bust cache version so frontend fetches fresh JSONs
        from app.r2_storage import upload_cache_version
        upload_cache_version()
        logger.info("Cache version updated")

    except Exception:
        logger.exception("JSON export to R2 failed")


def main():
    parser = argparse.ArgumentParser(description="Daily ingest + scan")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--symbols", nargs="+")
    parser.add_argument("--skip-eod2-sync", action="store_true")
    parser.add_argument("--skip-scanner", action="store_true")
    parser.add_argument("--force", action="store_true", help="Skip staleness check (for manual weekend runs)")
    args = parser.parse_args()

    # Step 1: Sync EOD2
    from scripts.sync import run_eod2_sync
    if not args.skip_eod2_sync:
        run_eod2_sync()

    # Verify EOD2 data is reasonably fresh (within last 3 days)
    from app.ingest import EOD2_DAILY_DIR
    from datetime import date, timedelta
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
    test_file = os.path.join(eod2_dir, "bse.csv")
    if os.path.isfile(test_file):
        import pandas as pd
        last_line = pd.read_csv(test_file, usecols=[0]).iloc[-1, 0]
        last_date = pd.to_datetime(last_line).date()
        cutoff = date.today() - timedelta(days=3)
        if last_date < cutoff and not args.force:
            logger.warning("EOD2 data is stale (%s, cutoff %s) — skipping ingest/scanner, running export only", last_date, cutoff)
            export_json_to_r2()
            return
        logger.info("EOD2 data date: %s (today: %s)", last_date, date.today())

        # Skip if we already processed this date (avoids redundant fallback runs)
        if not args.force:
            sb = get_supabase_client()
            r = sb.table('prices').select('ts').order('ts', desc=True).limit(1).execute()
            db_date = r.data[0]['ts'] if r.data else None
            if db_date and db_date == str(last_date):
                logger.info("Data for %s already processed — skipping (use --force to override)", last_date)
                return

    # Step 2: Ingest stocks → R2
    from app.ingest import ingest_daily_data
    adjusted_data = ingest_daily_data(symbols=args.symbols, limit=args.limit)

    # Step 3: Ingest indices → Supabase + R2
    from scripts.refresh_indices import refresh_indices
    refresh_indices()

    # Step 4: Refresh prices (using adjusted data — no re-reading CSVs)
    if adjusted_data:
        refresh_prices(adjusted_data)

    # Step 5: Refresh market data (sectors + RS — reads from indices table)
    refresh_market()

    # Step 5b: Market breadth (uses adjusted data)
    if adjusted_data:
        try:
            from app.market_data import compute_market_breadth
            from datetime import date
            breadth = compute_market_breadth(adjusted_data)
            if breadth:
                sb = get_supabase_client()
                breadth['date'] = date.today().isoformat()
                # Current snapshot (overwritten daily)
                sb.table('market_cache').upsert({'sector': '_breadth', 'data': breadth}, on_conflict='sector').execute()
                # Dated history (one row per day, keeps accumulating)
                sb.table('market_cache').upsert({'sector': f"_breadth_{breadth['date']}", 'data': breadth}, on_conflict='sector').execute()
                logger.info("Breadth: %d%% > 200SMA, %d%% > 50SMA, %d highs / %d lows",
                            breadth['above_200_pct'], breadth['above_50_pct'],
                            breadth['new_52w_highs'], breadth['new_52w_lows'])
        except Exception:
            logger.exception("Breadth computation failed")

    # Step 5c: Full-universe RS top 50 (uses adjusted data)
    if adjusted_data:
        try:
            from app.market_data import compute_full_universe_rs
            top_rs, sector_rs = compute_full_universe_rs(adjusted_data, top_n=50)
            if top_rs:
                sb = get_supabase_client()
                sb.table('market_cache').upsert({'sector': '_top_rs', 'data': top_rs}, on_conflict='sector').execute()
                # Per-sector top 10
                rows = [{'sector': f'_sector_rs_{sec}', 'data': stocks} for sec, stocks in sector_rs.items()]
                if rows:
                    for i in range(0, len(rows), 500):
                        sb.table('market_cache').upsert(rows[i:i+500], on_conflict='sector').execute()
                logger.info("Top RS: %d stocks, %d sectors stored", len(top_rs), len(sector_rs))
        except Exception:
            logger.exception("Full-universe RS failed")

    if args.skip_scanner:
        return

    # (signals deleted per-stock inside scanner before new ones are written)

    # Step 6: Run scanner (parallel with ProcessPoolExecutor for true CPU parallelism)
    from app.scanner import scan_symbol_pure, flush_batches, _signal_batch, _signal_history_batch, _sr_batch, _delete_symbols
    from concurrent.futures import ProcessPoolExecutor, as_completed
    import multiprocessing

    workers = min(multiprocessing.cpu_count(), 4)  # GH Actions has 2 cores
    items = list(adjusted_data.items())
    ok, failed = 0, 0

    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(scan_symbol_pure, sym, df): sym for sym, df in items}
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
                        'symbol': sig['symbol'], 'pattern': sig['pattern'],
                        'signal_type': sig['signal_type'], 'detected_on': sig['detected_on'],
                        'confidence': sig.get('confidence'), 'buy_price': sig.get('buy_price'),
                        'stop_loss': sig.get('stop_loss'), 'target_price': sig.get('target_price'),
                        'risk_reward': sig.get('risk_reward'),
                        'status': sig.get('drawing', {}).get('status'),
                    })
                sr = result.get('sr')
                if sr:
                    _sr_batch.append(sr)
                if result.get('signals'):
                    print(f"  {sym}: {len(result['signals'])} signals queued")
                ok += 1
            except Exception:
                logger.exception("Scanner failed: %s", sym)
                failed += 1

    logger.info("Scanner done: %d ok, %d failed", ok, failed)

    # Flush batched S/R + signal deletes
    flush_batches()
    logger.info("Batched writes flushed")

    # Step 7: Export JSON to R2 CDN
    export_json_to_r2()

    # Bust CDN cache — after all data (CSVs + JSONs) is written
    try:
        from app.r2_storage import upload_cache_version
        upload_cache_version()
        logger.info("Cache version updated")
    except Exception:
        pass

    # Step 8: Refresh signal outcomes (track record)
    try:
        from scripts.refresh_signal_outcomes import refresh_outcomes
        refresh_outcomes()
    except Exception:
        logger.exception("Signal outcome refresh failed")

    # Step 9: Telegram alerts
    try:
        sb = get_supabase_client()
        today = __import__('datetime').date.today().isoformat()

        # Send signal alerts (breakouts, retests, breakdowns)
        r = sb.table('signals').select('*').eq('detected_on', today).order('confidence', desc=True).limit(30).execute()
        today_signals = r.data or []
        actionable = [s for s in today_signals if s.get('drawing', {}).get('status') in
                      ('BREAKOUT', 'BREAKOUT_WEAK', '52W_BREAKOUT', 'ENTRY')]
        from app.telegram import send_signal_alerts, send_market_summary, send_result_alerts, send_signal_with_chart
        if actionable:
            send_signal_alerts(actionable)
            logger.info("Telegram: %d signal alerts sent", len(actionable))

            # Send chart images for top 5 breakouts
            try:
                from app.chart_image import generate_signal_chart, upload_chart_to_r2
                top_charts = [s for s in actionable if s.get('drawing', {}).get('status') in ('BREAKOUT', 'BREAKOUT_WEAK', '52W_BREAKOUT')][:5]
                for sig in top_charts:
                    sym = sig['symbol']
                    if sym not in adjusted_data:
                        continue
                    df = adjusted_data[sym].copy()
                    png = generate_signal_chart(sym, sig, df)
                    if png:
                        url = upload_chart_to_r2(png, sym, sig.get('pattern', 'signal'))
                        if url:
                            send_signal_with_chart(sig, url)
                            logger.info("Telegram chart sent: %s", sym)
            except Exception:
                logger.exception("Telegram chart generation failed")

            # Signal of the Day — highest confidence breakout
            try:
                from app.telegram import send_signal_of_the_day
                breakout_signals = [s for s in actionable if s.get('drawing', {}).get('status') in ('BREAKOUT', '52W_BREAKOUT')]
                if breakout_signals:
                    best = max(breakout_signals, key=lambda s: s.get('confidence', 0))
                    send_signal_of_the_day(best)
                    logger.info("Telegram: Signal of the Day sent: %s", best['symbol'])
            except Exception:
                logger.exception("Signal of the Day failed")

        # Send market summary
        try:
            market_row = sb.table('market_cache').select('data').eq('sector', '_breadth').limit(1).execute()
            nifty_row = sb.table('indices').select('close').eq('name', 'Nifty 50').order('date', desc=True).limit(2).execute()
            if market_row.data and nifty_row.data:
                breadth = market_row.data[0]['data']
                n_close = float(nifty_row.data[0]['close'])
                n_prev = float(nifty_row.data[1]['close']) if len(nifty_row.data) > 1 else n_close
                n_chg = (n_close - n_prev) / n_prev * 100 if n_prev else 0
                hl = breadth.get('hl_ratio', 0)
                p50 = breadth.get('above_50_pct', 0)
                regime = 'STRONG' if hl >= 2 and p50 >= 55 else 'HEALTHY' if hl >= 1 and p50 >= 45 else 'MIXED' if p50 >= 35 else 'WEAK'
                send_market_summary(breadth, regime, n_close, n_chg)
                logger.info("Telegram: market summary sent")

                # Generate and send market summary image
                try:
                    sector_rows = sb.table('market_cache').select('data').not_.like('sector', '_%').execute()
                    sector_data = [r['data'] for r in (sector_rows.data or [])]
                    from app.market_image import generate_market_summary, upload_market_summary
                    png = generate_market_summary(breadth, sector_data, today_signals, n_close, n_chg)
                    if png:
                        url = upload_market_summary(png)
                        if url:
                            from app.telegram import _send_photo
                            _send_photo(url, "📊 Daily Market Summary — scanbreakout.com")
                            logger.info("Telegram: market summary image sent")
                except Exception:
                    logger.exception("Market summary image failed")
        except Exception:
            logger.exception("Telegram market summary failed")

        # Send result alerts (next 2 days)
        try:
            from datetime import timedelta
            cutoff = (__import__('datetime').date.today() + timedelta(days=2)).isoformat()
            r = sb.table('result_calendar').select('symbol, meeting_date').lte('meeting_date', cutoff).gte('meeting_date', today).execute()
            if r.data:
                send_result_alerts(r.data)
                logger.info("Telegram: %d result alerts sent", len(r.data))
        except Exception:
            logger.exception("Telegram result alerts failed")

    except Exception:
        logger.exception("Telegram notification failed")

    # Step 10: Twitter/X posts
    try:
        from app.twitter import post_daily_signals, post_market_summary
        post_daily_signals(today_signals)

        # Market summary tweet (reuse breadth + nifty data already fetched above)
        try:
            market_row = sb.table('market_cache').select('data').eq('sector', '_breadth').limit(1).execute()
            nifty_row = sb.table('indices').select('close').eq('name', 'Nifty 50').order('date', desc=True).limit(2).execute()
            if market_row.data and nifty_row.data:
                breadth = market_row.data[0]['data']
                n_close = float(nifty_row.data[0]['close'])
                n_prev = float(nifty_row.data[1]['close']) if len(nifty_row.data) > 1 else n_close
                n_chg = (n_close - n_prev) / n_prev * 100 if n_prev else 0
                post_market_summary(breadth, n_chg)
        except Exception:
            logger.exception("Twitter market summary failed")
    except Exception:
        logger.exception("Twitter posting failed")
    try:
        sb = get_supabase_client()
        today = __import__('datetime').date.today().isoformat()
        r = sb.table('signals').select('*').eq('detected_on', today).order('confidence', desc=True).limit(20).execute()
        signals = r.data or []

        wl = sb.table('watchlist').select('symbol').execute()
        wl_symbols = [row['symbol'] for row in wl.data] if wl.data else []
        news = {}
        if wl_symbols:
            from app.news import fetch_news_for_symbols
            news = fetch_news_for_symbols(wl_symbols)

        from app.notify import send_daily_digest
        if send_daily_digest(signals, news):
            logger.info("WhatsApp digest sent")
        else:
            logger.info("WhatsApp digest skipped (no data or not configured)")
    except Exception:
        logger.exception("WhatsApp notification failed")


if __name__ == "__main__":
    main()
