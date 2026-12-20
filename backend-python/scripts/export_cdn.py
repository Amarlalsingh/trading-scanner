"""CDN export — uploads all JSON snapshots to Cloudflare R2.

All files are overwritten daily. History is preserved elsewhere:
  - Price history:   candle CSVs on R2
  - Signal history:  signal_history table in Supabase
  - Breadth history: _breadth_DATE rows in market_cache
"""
import json
import logging
import os
import tempfile

logger = logging.getLogger("export_cdn")


def export_all(sb, symbols=None) -> None:
    """Upload all JSON snapshots to R2 CDN and bust the cache version.

    Args:
        sb: Supabase client
        symbols: if given, only these symbols' per-symbol files (api/signals/X.json, sr/x.json) are
            re-uploaded; the combined files are always complete. The F&O-only weekday run passes the
            F&O list (the per-symbol S/R upload alone takes ~50 min for all ~3,500 stocks).
    """
    keep = None if symbols is None else {s.upper() for s in symbols}
    from app.r2_storage import get_r2_client, BUCKET, ACCESS_KEY, upload_cache_version

    if not ACCESS_KEY:
        logger.warning("R2 not configured — skipping CDN export")
        return

    client = get_r2_client()

    def fetch_all(table: str, select: str = '*', order: str = None) -> list:
        """Paginate through all rows (Supabase caps at 1000 per request)."""
        rows, offset, PAGE = [], 0, 1000
        while True:
            q = sb.table(table).select(select).range(offset, offset + PAGE)
            if order:
                q = q.order(order)
            batch = (q.execute().data or [])
            rows.extend(batch)
            if len(batch) < PAGE:
                break
            offset += PAGE
        return rows

    def upload(key: str, data) -> None:
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            json.dump(data, f, default=str)
            f.flush()
            client.upload_file(
                f.name, BUCKET, key,
                ExtraArgs={'ContentType': 'application/json', 'CacheControl': 'public, max-age=300'},
            )
            os.unlink(f.name)

    try:
        # prices.json
        rows = fetch_all('prices')
        upload('api/prices.json', rows)
        logger.info("CDN: prices.json (%d rows)", len(rows))

        # signals.json
        rows = fetch_all('signals')
        upload('api/signals.json', rows)
        logger.info("CDN: signals.json (%d rows)", len(rows))

        # Per-symbol signal files for faster loading
        signals_by_symbol = {}
        for signal in rows:
            symbol = signal.get('symbol')
            if symbol:
                if symbol not in signals_by_symbol:
                    signals_by_symbol[symbol] = []
                signals_by_symbol[symbol].append(signal)
        
        # Upload per-symbol signal files
        n = 0
        for symbol, symbol_signals in signals_by_symbol.items():
            if keep is None or symbol.upper() in keep:
                upload(f'api/signals/{symbol}.json', symbol_signals)
                n += 1
        logger.info("CDN: %d per-symbol signal files uploaded", n)

        # fundamentals.json
        rows = fetch_all('fundamentals')
        upload('api/fundamentals.json', rows)
        logger.info("CDN: fundamentals.json (%d rows)", len(rows))

        # market.json — all market_cache rows except S/R (_sr_ prefix)
        all_market = fetch_all('market_cache', select='sector, data')
        market_rows = [r for r in all_market if not r['sector'].startswith('_sr_')]
        upload('api/market.json', market_rows)
        logger.info("CDN: market.json (%d rows)", len(market_rows))

        # results.json — upcoming result calendar
        rows = fetch_all('result_calendar', order='meeting_date')
        upload('api/results.json', rows)
        logger.info("CDN: results.json (%d rows)", len(rows))

        # result_history.json — keyed by symbol
        try:
            rows = fetch_all('result_history')
            upload('api/result_history.json', {r['symbol']: r['data'] for r in rows if r.get('data')})
            logger.info("CDN: result_history.json (%d symbols)", len(rows))
        except Exception:
            logger.debug("result_history table not found — skipping")

        # concall_guidance.json — keyed by symbol, list of quarters
        try:
            rows = fetch_all('concall_guidance')
            cg: dict = {}
            for row in rows:
                cg.setdefault(row['symbol'], []).append({
                    'quarter':           row['quarter'],
                    'company_summary':   row.get('company_summary', ''),
                    'guidance':          row.get('guidance', []),
                    'actuals':           row.get('actuals', []),
                    'highlights':        row.get('highlights', []),
                    'risks':             row.get('risks', []),
                    'tone':              row.get('tone', 'neutral'),
                    'tone_reasoning':    row.get('tone_reasoning', ''),
                    'prev_guidance_met': row.get('prev_guidance_met', []),
                    'key_quote':         row.get('key_quote', ''),
                    'analyst_concerns':  row.get('analyst_concerns', []),
                    'growth_drivers':    row.get('growth_drivers', []),
                    'market_position':   row.get('market_position', {}),
                    'capex_cycle':       row.get('capex_cycle', {}),
                    'transcript_url':    row.get('transcript_url', ''),
                })
            upload('api/concall_guidance.json', cg)
            logger.info("CDN: concall_guidance.json (%d symbols)", len(cg))
        except Exception:
            logger.debug("concall_guidance table not found — skipping")

        # sr.json — support/resistance keyed by symbol + individual files
        sr_rows = [r for r in all_market if r['sector'].startswith('_sr_')]
        upload('api/sr.json', {r['sector'].replace('_sr_', ''): r['data'] for r in sr_rows})
        n = 0
        for r in sr_rows:
            sym = r['sector'].replace('_sr_', '')
            if keep is None or sym.upper() in keep:
                upload(f'sr/{sym.lower()}.json', r['data'])
                n += 1
        logger.info("CDN: sr.json + %d individual S/R files", n)

        # Bust cache so frontend fetches fresh data
        upload_cache_version()
        logger.info("CDN: cache version bumped")

        # meta.json — site stats (Telegram subscribers, scan count)
        meta: dict = {'scanned_stocks': 3000}
        try:
            import requests
            token = os.getenv('TELEGRAM_BOT_TOKEN')
            channel = os.getenv('TELEGRAM_CHANNEL_ID', '@ScanToTrade')
            if token:
                r = requests.get(f'https://api.telegram.org/bot{token}/getChatMembersCount',
                                 params={'chat_id': channel}, timeout=5)
                count = r.json().get('result', 0)
                if count > 0:
                    meta['telegram_subscribers'] = count
        except Exception:
            pass
        upload('api/meta.json', meta)
        logger.info("CDN: meta.json %s", meta)

    except Exception:
        logger.exception("CDN export failed")
