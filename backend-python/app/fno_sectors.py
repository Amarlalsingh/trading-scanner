"""Sector strength across the F&O universe (information only).

Each sector is an equal-weight basket of its F&O stocks (config/fno_sectors.json),
compared with the equal-weight average of all F&O stocks over 1, 3 and 6 months.
Sectors are ranked on the sum of those three relative-strength ranks.

Tested 2011-2026 as a filter on the live buys and weekly momentum: it did not
help. Buys in the weakest third of sectors did best per trade (early leaders of
a sector turn, e.g. COFORGE before IT turned), and sector filters moved portfolio
returns only within the noise. So this is context for the reader, not a rule.
"""
from __future__ import annotations

import json
import os
from typing import Dict, List

import numpy as np
import pandas as pd

MAP_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "fno_sectors.json")
MIN_MEMBERS = 3
WINDOWS = {"1m": 21, "3m": 63, "6m": 126}


def load_map(path: str = MAP_PATH) -> Dict[str, str]:
    with open(path) as f:
        groups = json.load(f)["sectors"]
    return {s: g for g, syms in groups.items() for s in syms}


def _ranked(rs: pd.DataFrame, at: int) -> pd.Series:
    """Combined 1/3/6-month relative-strength rank of every sector at row ``at`` (1 = strongest)."""
    tot = pd.Series(0.0, index=rs.columns)
    for n in WINDOWS.values():
        if at - n < 0:
            return pd.Series(dtype=float)
        tot += (rs.iloc[at] / rs.iloc[at - n] - 1).rank(ascending=False)
    return tot.rank(method="first")


def sector_strength(prepared: Dict[str, pd.DataFrame], sector_of: Dict[str, str] | None = None) -> dict:
    sector_of = sector_of if sector_of is not None else load_map()
    cl = pd.DataFrame({s: pd.Series(d.close.to_numpy(float), index=pd.DatetimeIndex(d.date))
                       for s, d in prepared.items()}).sort_index().ffill(limit=5)
    if len(cl) < max(WINDOWS.values()) + 30:
        return {"as_of": None, "rows": [], "sector_of": {}}
    rets = cl.pct_change(fill_method=None)
    avg = (1 + rets.mean(axis=1).fillna(0)).cumprod()
    e50 = cl.ewm(span=50, adjust=False).mean()
    members: Dict[str, List[str]] = {}
    for s in cl.columns:
        members.setdefault(sector_of.get(s, "Other"), []).append(s)
    members = {g: m for g, m in members.items() if g != "Other" and len(m) >= MIN_MEMBERS}
    idx = pd.DataFrame({g: (1 + rets[m].mean(axis=1).fillna(0)).cumprod() for g, m in members.items()})
    rs = idx.div(avg, axis=0)
    last = len(idx) - 1
    now, before = _ranked(rs, last), _ranked(rs, last - 21)
    rows = []
    for g, m in members.items():
        def ret(n, g=g):
            return float((idx[g].iloc[-1] / idx[g].iloc[-1 - n] - 1) * 100)

        def vs(n, g=g):
            return float((rs[g].iloc[-1] / rs[g].iloc[-1 - n] - 1) * 100)
        chg3 = (cl[m].iloc[-1] / cl[m].iloc[-1 - 63] - 1).dropna().sort_values(ascending=False)
        rows.append({"sector": g, "rank": int(now[g]), "rank_month_ago": int(before[g]) if g in before else None,
                     "stocks": len(m), "ret_1m": ret(21), "ret_3m": ret(63), "ret_6m": ret(126),
                     "vs_fno_1m": vs(21), "vs_fno_3m": vs(63), "vs_fno_6m": vs(126),
                     "above_50ema_pct": float((cl[m].iloc[-1] > e50[m].iloc[-1]).mean() * 100),
                     "leaders": list(chg3.index[:3])})
    rows.sort(key=lambda r: r["rank"])
    return {"as_of": cl.index[-1].date().isoformat(), "of": len(rows), "rows": rows,
            "fno_avg": {k: float((avg.iloc[-1] / avg.iloc[-1 - n] - 1) * 100) for k, n in WINDOWS.items()},
            "sector_of": {s: g for g, m in members.items() for s in m}}


def telegram_line(sec: dict, top: int = 4, bottom: int = 3) -> str | None:
    rows = sec.get("rows") or []
    if len(rows) < top + bottom:
        return None
    strong = [r["sector"] for r in rows[:top] if r["vs_fno_3m"] > 0]
    weak = [r["sector"] for r in rows[-bottom:][::-1] if r["vs_fno_3m"] < 0]
    if not strong and not weak:
        return None
    parts = []
    if strong:
        parts.append("Strong: " + ", ".join(strong))
    if weak:
        parts.append("Weak: " + ", ".join(weak))
    return " · ".join(parts)
