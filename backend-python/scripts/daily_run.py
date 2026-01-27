#!/usr/bin/env python3
"""
Daily runner: ingest daily candles (primary with optional fallback) then run scanner.

Usage examples:
  python3 backend-python/scripts/daily_run.py --parallel 8 --limit 200

The script tries to import the project's backend package so it can call:
  - `app.ingest.ingest_daily_data(symbols: List[str])`
  - `app.scanner.run_insights_for_symbol(symbol: str)`

If a fallback ingest function named `fallback_ingest` exists in `app.ingest`,
it will be invoked when the primary ingest raises an exception.
"""
import argparse
import logging
import multiprocessing
import os
import sys
import traceback

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
# Add backend-python to sys.path so we can import app.* modules
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger('daily_run')


def load_symbols_from_csv(path):
    """Fallback: read symbols from a CSV file with a `symbol` or first-column header."""
    symbols = []
    try:
        import csv

        with open(path, 'r', newline='') as f:
            reader = csv.reader(f)
            header = next(reader, None)
            # If header looks like 'symbol' accept it, otherwise treat first row as symbol
            if header and ('symbol' in [h.lower() for h in header]):
                idx = [h.lower() for h in header].index('symbol')
                for row in reader:
                    if len(row) > idx and row[idx].strip():
                        symbols.append(row[idx].strip())
            else:
                # include header as a symbol if it wasn't a header
                if header:
                    symbols.append(header[0].strip())
                for row in reader:
                    if row:
                        symbols.append(row[0].strip())
    except FileNotFoundError:
        logger.warning('CSV at %s not found', path)
    except Exception:
        logger.exception('Failed reading symbols CSV %s', path)
    return [s for s in symbols if s]


def process_symbol(symbol):
    symbol = symbol.strip()
    if not symbol:
        return (symbol, 'skipped', 'empty')
    # Import modules inside worker to avoid pickling module objects
    try:
        from app import ingest as ingest_module
        from app import scanner as scanner_module
    except Exception:
        logger.exception('Failed to import app modules in worker')
        return (symbol, 'ingest_failed', 'import_error')

    try:
        logger.info('Ingesting %s (primary)', symbol)
        ingest_module.ingest_daily_data([symbol])
        ingest_ok = True
        ingest_note = 'primary'
    except Exception as e:
        logger.exception('Primary ingest failed for %s', symbol)
        ingest_ok = False
        ingest_note = f'primary-failed: {e}'
        fb = getattr(ingest_module, 'fallback_ingest', None)
        if callable(fb):
            try:
                logger.info('Trying fallback ingest for %s', symbol)
                fb([symbol])
                ingest_ok = True
                ingest_note = 'fallback'
            except Exception:
                logger.exception('Fallback ingest also failed for %s', symbol)

    if not ingest_ok:
        return (symbol, 'ingest_failed', ingest_note)

    try:
        logger.info('Running scanner for %s', symbol)
        scanner_module.run_insights_for_symbol(symbol)
        return (symbol, 'ok', ingest_note)
    except Exception:
        logger.exception('Scanner failed for %s', symbol)
        return (symbol, 'scanner_failed', traceback.format_exc())


def main(argv=None):
    parser = argparse.ArgumentParser(description='Daily ingest + scan runner')
    parser.add_argument('--parallel', help='Number of worker processes', type=int, default=4)
    parser.add_argument('--limit', help='Limit number of symbols (for quick runs)', type=int, default=None)
    args = parser.parse_args(argv)

    # import app modules dynamically
    try:
        from app import ingest as ingest_module
        from app import scanner as scanner_module
    except Exception:
        # attempt relative import if layout differs
        logger.exception('Failed to import app modules. Ensure backend-python is on PYTHONPATH.')
        raise

    # Always load symbols from EQUITY_L.csv at repo root
    csv_path = os.path.join(os.path.dirname(ROOT), 'EQUITY_L.csv')
    symbols = load_symbols_from_csv(csv_path)
    if args.limit:
        symbols = symbols[: args.limit]

    if not symbols:
        logger.error('No symbols to process. Ensure EQUITY_L.csv exists at repo root: %s', csv_path)
        return 2

    logger.info('Processing %d symbols (parallel=%d)', len(symbols), args.parallel)

    # pool map
    with multiprocessing.Pool(processes=args.parallel) as pool:
        jobs = [pool.apply_async(process_symbol, (s,)) for s in symbols]
        results = [j.get() for j in jobs]

    # Summarize results
    ok = [r for r in results if r[1] == 'ok']
    ingest_failed = [r for r in results if r[1] == 'ingest_failed']
    scan_failed = [r for r in results if r[1] == 'scanner_failed']

    logger.info('Run complete: %d ok, %d ingest_failed, %d scan_failed', len(ok), len(ingest_failed), len(scan_failed))
    if ingest_failed or scan_failed:
        logger.warning('Some symbols failed; check logs for details')

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
