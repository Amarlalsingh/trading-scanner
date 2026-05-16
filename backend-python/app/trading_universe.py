"""Helpers for named trading universes."""
from __future__ import annotations

import os


_DERIVATIVES_PATH = os.path.join(
    os.path.dirname(__file__),
    "..",
    "config",
    "derivatives_universe.txt",
)


def get_derivatives_universe() -> list[str]:
    """Return the configured F&O trading universe."""
    path = os.path.abspath(_DERIVATIVES_PATH)
    if not os.path.isfile(path):
        return []

    symbols: list[str] = []
    seen: set[str] = set()
    with open(path) as f:
        for raw in f:
            sym = raw.strip().upper()
            if not sym or sym.startswith("#") or sym in seen:
                continue
            seen.add(sym)
            symbols.append(sym)
    return symbols
