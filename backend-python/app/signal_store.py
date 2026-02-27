"""Signal history storage on R2 (replaces Supabase signal_history table).

All signal history is stored as a single JSON file on R2.
Read/write operations load/save the full file.
This is fine for ~20K signals (~2MB JSON).
"""
import json
import logging
import tempfile
import os
from typing import List, Dict, Optional

logger = logging.getLogger("signal_store")


def _get_r2():
    from app.r2_storage import get_r2_client, BUCKET, ACCESS_KEY, PUBLIC_URL as R2_PUBLIC_URL
    if not ACCESS_KEY:
        return None, None, None
    return get_r2_client(), BUCKET, R2_PUBLIC_URL


KEY = 'data/signal_history.json'


def load_signals() -> List[Dict]:
    """Load all signals from R2."""
    client, bucket, public_url = _get_r2()
    if not client:
        return []
    try:
        with tempfile.NamedTemporaryFile(suffix='.json', delete=False) as f:
            client.download_file(bucket, KEY, f.name)
            with open(f.name) as fh:
                data = json.load(fh)
            os.unlink(f.name)
            return data
    except Exception:
        logger.info("No existing signal history on R2, starting fresh")
        return []


def save_signals(signals: List[Dict]):
    """Save all signals to R2."""
    client, bucket, _ = _get_r2()
    if not client:
        return
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        json.dump(signals, f, default=str)
        f.flush()
        client.upload_file(f.name, bucket, KEY,
            ExtraArgs={'ContentType': 'application/json'})
        os.unlink(f.name)
    logger.info("Saved %d signals to R2", len(signals))


def add_signals(new_signals: List[Dict]):
    """Add new signals, dedup by (symbol, pattern, detected_on)."""
    existing = load_signals()
    seen = {(s['symbol'], s['pattern'], s['detected_on']) for s in existing}
    added = 0
    for s in new_signals:
        key = (s['symbol'], s['pattern'], s['detected_on'])
        if key not in seen:
            existing.append(s)
            seen.add(key)
            added += 1
    if added:
        save_signals(existing)
        logger.info("Added %d new signals (%d total)", added, len(existing))


def update_outcomes(updates: List[Dict]):
    """Update outcomes for signals by (symbol, pattern, detected_on) key."""
    if not updates:
        return
    signals = load_signals()
    update_map = {(u['symbol'], u['pattern'], u['detected_on']): u for u in updates}
    changed = 0
    for s in signals:
        key = (s['symbol'], s['pattern'], s['detected_on'])
        if key in update_map:
            u = update_map[key]
            s['outcome'] = u['outcome']
            s['actual_return_pct'] = u.get('actual_return_pct')
            s['outcome_date'] = u.get('outcome_date')
            changed += 1
    if changed:
        save_signals(signals)
        logger.info("Updated %d outcomes", changed)
