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
        'ema_periods':     [10, 20, 50],
        'min_above_pct':   80,
        'min_bounces':     3,
        'sl_pct':          0.02,
        'entry_proximity': 0.0125,
        'support_tolerance': 0.0125,
        'hold_days':       40,
        'max_crossings_below': 1,
        'max_consecutive_below': 3,
        'exit_confirm_days': 2,
        'require_stage2':  True,
        'require_rs_positive': True,
    },
    'breakout': {
        'lookback_days':      260,
        'min_volume_ratio':   1.2,
        'max_dist_from_high': 0.01,
        'sl_pct':             0.07,
        'rr_target':          2.0,
        'hold_days':          45,
    },
    'MACD Crossover': {
        'fast': 12, 'slow': 26, 'signal': 9, 'hold_days': 20,
    },
    'Supertrend': {
        'period': 10, 'multiplier': 3.0, 'hold_days': 20,
    },
    'RSI Divergence': {
        'period': 14, 'oversold': 40, 'diverge_min': 3, 'hold_days': 20,
    },
}

_cache: dict | None = None


def get_params(pattern_type: str) -> dict:
    """Return optimized params for a pattern type. Falls back to defaults."""
    global _cache
    if _cache is None:
        _cache = _load()
    return _cache.get(pattern_type, DEFAULTS.get(pattern_type, {}))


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
