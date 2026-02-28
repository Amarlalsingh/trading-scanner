"""Load optimized strategy parameters from config/optimized_params.json.

Falls back to defaults if the file doesn't exist or is malformed.
The optimizer writes this file after each run.
"""
import json
import os
import logging

logger = logging.getLogger(__name__)

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), '..', 'config', 'optimized_params.json')

# Defaults — used when no optimized params exist yet
DEFAULTS = {
    'surfer': {
        'ema_periods':     [9, 21, 50, 63],
        'min_above_pct':   75,
        'min_bounces':     3,
        'sl_pct':          0.02,
        'entry_proximity': 0.015,
        'hold_days':       40,
    },
    'breakout': {
        'lookback_days':      260,
        'min_volume_ratio':   1.2,
        'max_dist_from_high': 0.01,
        'sl_pct':             0.07,
        'rr_target':          2.0,
        'hold_days':          45,
    },
}

_cache: dict | None = None


def get_params(pattern_type: str) -> dict:
    """Return optimized params for pattern_type ('surfer' or 'breakout').
    
    Falls back to defaults if no optimized params exist.
    Cached after first load.
    """
    global _cache
    if _cache is None:
        _cache = _load()
    return _cache.get(pattern_type, DEFAULTS[pattern_type])


def _load() -> dict:
    path = os.path.abspath(_CONFIG_PATH)
    if not os.path.isfile(path):
        logger.debug("No optimized params found at %s — using defaults", path)
        return {}
    try:
        with open(path) as f:
            params = json.load(f)
        logger.info("Loaded optimized params from %s", path)
        return params
    except Exception as e:
        logger.warning("Failed to load optimized params: %s — using defaults", e)
        return {}
