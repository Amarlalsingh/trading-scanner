"""NSE trading days: weekdays that are not exchange holidays (config/nse_holidays.json).

Dates past the list's `covered_until` are treated as trading days on weekdays and logged once,
so a stale list degrades to the old weekday-only behaviour instead of failing.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, timedelta
from functools import lru_cache

logger = logging.getLogger(__name__)
PATH = os.path.join(os.path.dirname(__file__), "..", "config", "nse_holidays.json")


@lru_cache(maxsize=1)
def _load():
    try:
        with open(PATH) as f:
            cfg = json.load(f)
        return frozenset(date.fromisoformat(x) for x in cfg["holidays"]), date.fromisoformat(cfg["covered_until"])
    except Exception:
        logger.exception("NSE holiday list unreadable; using weekdays only")
        return frozenset(), date.min


_warned = set()


def is_trading_day(d: date) -> bool:
    hol, until = _load()
    if d > until and d.year not in _warned:
        _warned.add(d.year)
        logger.warning("NSE holiday list ends %s; %s treated as weekday-only. Update config/nse_holidays.json", until, d)
    return d.weekday() < 5 and d not in hol


def next_session(d: date) -> date:
    nxt = d + timedelta(days=1)
    while not is_trading_day(nxt):
        nxt += timedelta(days=1)
    return nxt


def prev_session(d: date) -> date:
    p = d - timedelta(days=1)
    while not is_trading_day(p):
        p -= timedelta(days=1)
    return p


def minus_sessions(d: date, n: int) -> date:
    while n > 0:
        d = prev_session(d)
        n -= 1
    return d


def is_week_last_session(d: date) -> bool:
    """True when no trading day follows d in the same Mon-Fri week (Friday, or Thursday before a Friday holiday)."""
    return next_session(d).isocalendar()[:2] != d.isocalendar()[:2]
