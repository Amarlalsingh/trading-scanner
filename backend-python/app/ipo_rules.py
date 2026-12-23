"""IPO breakout rule: what to do with every recently listed NSE stock, replayed from its first trading day.

  1. For the first 21 days after listing, only watch. The highest and lowest price of those days are the base.
  2. Buy at the next open after the first close above the base high. Used once per stock.
  3. Stop-loss = the base low. When a month ends as a doji (its body is under half of its range), the stop
     moves up to just under that month's low, for the next session on. The stop is never moved down.
  4. Sell half at +80% and the other half at +100%.

Only real IPOs count: first-day volume at least 3x the volume that follows. On a day when 6+ companies listed
together (mostly bulk moves from other exchanges) the first day's turnover must also be that of a real IPO.
Nothing here depends on state saved between runs.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from app import nse_calendar

BASE_DAYS = 21              # calendar days from listing that form the base
MIN_BASE_BARS = 8
WATCH_MONTHS = 36           # stop watching a stock that hasn't broken out this long after listing
T1, T2 = 1.8, 2.0           # sell half at +80%, the rest at +100%
DOJI_BODY = 0.5             # month's |close - open| under this share of its high-low range
MIN_TURNOVER = 2e7          # median daily turnover over 20 sessions, rupees
MIN_PRICE = 20.0
TICK = 0.05                 # the raised stop sits one tick under the month's low: a break, not a touch
IPO_VOLUME_RATIO = 3.0
BULK_LISTINGS = 6
# On the bulk days of 2026 the nine real IPOs traded Rs 284 crore or more on day one, the moved companies 29 at most.
BULK_DAY_TURNOVER = 1e9     # rupees
COLS = ("open", "high", "low", "close", "volume")


def is_ipo(volume: np.ndarray) -> Optional[bool]:
    """A real IPO trades far more on day one than afterwards. None = too early to tell."""
    later = volume[5:25]
    if len(later) < 3:
        return None
    med = float(np.median(later))
    return bool(med > 0 and volume[0] / med >= IPO_VOLUME_RATIO)


def bulk_dates(first_dates: List[date]) -> set:
    counts = pd.Series(first_dates).value_counts()
    return set(counts[counts >= BULK_LISTINGS].index)


def _month_is_doji(o, h, l, c, first: int, last: int) -> bool:
    rng = h[first:last + 1].max() - l[first:last + 1].min()
    return bool(rng > 0 and abs(c[last] - o[first]) < DOJI_BODY * rng)


def replay(df: pd.DataFrame, series: str = "EQ", posted: bool = False) -> dict:
    """Replay one stock from listing to its last row. Returns its status and, once bought, the trade.

    status: BASE (first 21 days), WATCH (no close above the base high yet), BUY (that close was the last row),
            OPEN, CLOSED, SKIPPED (broke out but not tradable), EXPIRED (watched too long), THIN (too few rows)
    posted: we already told people to buy it, so the filters no longer apply (a later split can change them).
    """
    d = [x.date() if hasattr(x, "date") else x for x in pd.to_datetime(df["date"])]
    o, h, l, c, v = (df[k].to_numpy(float) for k in COLS)
    n = len(d)
    out = {"listed": d[0], "close": c[-1], "bars": n}
    ready = d[0] + timedelta(days=BASE_DAYS)
    k = next((i for i, x in enumerate(d) if x >= ready), n)
    hi, lo = float(h[:k].max()), float(l[:k].min())
    out.update(base_high=hi, base_low=lo, base_until=ready)
    if k == n and nse_calendar.next_session(d[-1]) < ready:
        return {**out, "status": "BASE"}
    if k < MIN_BASE_BARS:
        return {**out, "status": "THIN"}
    above = np.flatnonzero(c[k:] > hi)
    if not len(above):
        old = d[-1] > d[0] + timedelta(days=round(WATCH_MONTHS * 30.44))
        return {**out, "status": "EXPIRED" if old else "WATCH", "to_go_pct": (hi / c[-1] - 1) * 100,
                "broke_low": bool(k < n and l[k:].min() < lo), "turnover": float(np.median((c * v)[-20:]))}
    t = k + int(above[0])
    out.update(signal_date=d[t], signal_close=float(c[t]))
    if not posted and d[t] > d[0] + timedelta(days=round(WATCH_MONTHS * 30.44)):
        return {**out, "status": "EXPIRED"}
    if not posted and (np.median((c * v)[max(0, t - 19):t + 1]) < MIN_TURNOVER or c[t] < MIN_PRICE):
        return {**out, "status": "SKIPPED", "why": "thinly traded"}
    if t == n - 1:
        if series != "EQ":
            return {**out, "status": "SKIPPED", "why": "not in the EQ series"}
        return {**out, "status": "BUY", "entry": float(c[t]), "stop": lo}
    i = t + 1
    if h[i] <= l[i]:
        return {**out, "status": "SKIPPED", "why": "locked at the circuit limit"}
    e = float(o[i])
    if lo >= e:
        return {**out, "status": "SKIPPED", "why": "opened below the stop-loss"}
    out.update(entry=e, entry_date=d[i], t1=e * T1, t2=e * T2)
    out.update(_follow(d, o, h, l, c, i, e, lo))
    return out


def _follow(d, o, h, l, c, i: int, e: float, stop: float) -> dict:
    """The trade from its entry row. `events` lists everything a holder had to act on, with its date."""
    n, half, got, events = len(d), False, 0.0, []
    month0 = next(x for x in range(i, -1, -1) if x == 0 or (d[x - 1].year, d[x - 1].month) != (d[x].year, d[x].month))

    def closed(j, px, why):
        ret = got + (0.5 if half else 1.0) * px / e - 1
        events.append({"date": d[j], "what": why, "price": px, "ret_pct": ret * 100})
        return {"status": "CLOSED", "why": why, "exit_date": d[j], "exit_px": px, "ret_pct": ret * 100,
                "half_sold": half, "stop": stop, "events": events, "days": j - i + 1}

    for j in range(i, n):
        if l[j] <= stop:
            return closed(j, float(min(o[j], stop)) if j > i else stop, "stop")
        if not half and h[j] >= T1 * e:
            px = max(T1 * e, float(o[j]))
            got, half = 0.5 * px / e, True
            if h[j] < T2 * e:
                events.append({"date": d[j], "what": "half", "price": px, "ret_pct": (px / e - 1) * 100})
        if half and h[j] >= T2 * e:
            return closed(j, max(T2 * e, float(o[j])), "target")
        nxt = d[j + 1] if j + 1 < n else nse_calendar.next_session(d[j])
        if (nxt.year, nxt.month) != (d[j].year, d[j].month):
            new = float(l[month0:j + 1].min()) - TICK
            if _month_is_doji(o, h, l, c, month0, j) and new > stop:
                events.append({"date": d[j], "what": "raise", "price": new, "from": stop})
                stop = new
            month0 = j + 1
    ret = got + (0.5 if half else 1.0) * c[-1] / e - 1
    return {"status": "OPEN", "stop": stop, "half_sold": half, "gain_pct": (c[-1] / e - 1) * 100,
            "ret_pct": ret * 100, "events": events, "days": n - i}


def scan(frames: Dict[str, pd.DataFrame], info: Dict[str, dict], as_of: date, posted=()) -> List[dict]:
    """Replay every real IPO in `frames`. `info`: symbol -> {name, listed, series} from NSE's list of equities."""
    first = {s: pd.to_datetime(df["date"].iloc[0]).date() for s, df in frames.items() if len(df)}
    new = {s for s, x in first.items() if abs((x - info[s]["listed"]).days) <= 7}
    bulk = bulk_dates([first[s] for s in new])
    rows = []
    for s in sorted(new):
        df = frames[s]
        if pd.to_datetime(df["date"].iloc[-1]).date() != as_of:
            continue
        if s in posted:
            rows.append({"symbol": s, "name": info[s]["name"], **replay(df, posted=True)})
            continue
        real = is_ipo(df["volume"].to_numpy(float))
        if real is False:
            continue
        if first[s] in bulk and float(df["close"].iloc[0]) * float(df["volume"].iloc[0]) < BULK_DAY_TURNOVER:
            continue
        r = replay(df, info[s].get("series", "EQ"))
        if real is None and r["status"] != "BASE":
            continue
        rows.append({"symbol": s, "name": info[s]["name"], **r})
    return rows
