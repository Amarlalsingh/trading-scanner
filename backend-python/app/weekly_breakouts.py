"""Weekly breakout rule for smaller NSE stocks (outside the 200 most traded), checked once a week.

  1. Pool: stocks ranked 201-1000 by median daily turnover over the last 50 sessions, priced at least Rs 20,
     trading at least Rs 1 crore a day.
  2. Buy at Monday's open (the next session) after a week closes above the highest price of the previous 52 weeks,
     when the week before did not, and the stock has beaten Nifty 50 over the past year (250 sessions).
  3. Sell at the next open after a week closes below the exit level. The level starts at the low of the breakout
     week and is raised every week to 15% under the highest weekly close since buying (the buy price counts as the first). It never goes down.
     Only weekly closes count: a stop-loss order that fires during the week sold far too early in the tests.

Backtested privately on all NSE stocks (incl. delisted) as they ranked at the time, against random buys near
a high with the same exit. Never quote backtest figures in posts, on the site or in this public repo.
Nothing here depends on state saved between runs.
"""
from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

LOOKBACK_WEEKS = 52
MIN_WEEKS = 40              # weeks of history needed before a 52-week high counts
RANK_FROM, RANK_TO = 201, 1000
TURNOVER_DAYS = 50
MIN_TURNOVER = 1e7          # rupees a day (median over TURNOVER_DAYS)
MIN_PRICE = 20.0
NIFTY_DAYS = 250
TRAIL = 0.15                # exit level: 15% under the highest weekly close since buying


def weekly(df: pd.DataFrame) -> pd.DataFrame:
    """Daily OHLCV (column 'date') -> one row per Monday-Friday week, indexed by the week's last trading date."""
    d = df.assign(date=pd.to_datetime(df["date"])).sort_values("date")
    wk = d.groupby(d["date"].dt.to_period("W-FRI"))
    out = pd.DataFrame({"end": wk["date"].last(), "open": wk["open"].first(), "high": wk["high"].max(),
                        "low": wk["low"].min(), "close": wk["close"].last()})
    return out.set_index("end")


def breakout_flags(w: pd.DataFrame) -> pd.Series:
    """True for a week that closed above the prior 52 weeks' high when the week before had not."""
    prior = w["high"].rolling(LOOKBACK_WEEKS, min_periods=MIN_WEEKS).max().shift(1)
    above = w["close"] > prior
    return above & ~above.shift(1, fill_value=False)


def turnover(df: pd.DataFrame) -> float:
    """Median daily turnover (close x volume) over the last TURNOVER_DAYS sessions, rupees."""
    t = (df["close"] * df["volume"]).tail(TURNOVER_DAYS)
    return float(t.median()) if len(t) >= TURNOVER_DAYS * 0.8 else 0.0


def year_return(closes: pd.Series, as_of: date) -> Optional[float]:
    """Return over the last NIFTY_DAYS sessions up to as_of; closes indexed by date."""
    c = closes[closes.index <= pd.Timestamp(as_of)]
    if len(c) <= NIFTY_DAYS:
        return None
    return float(c.iloc[-1] / c.iloc[-1 - NIFTY_DAYS] - 1)


def ranks(frames: Dict[str, pd.DataFrame]) -> Dict[str, int]:
    """Rank every stock by turnover (1 = most traded). Stocks under the price or turnover floor get no rank."""
    t = {s: turnover(f) for s, f in frames.items()}
    t = {s: v for s, v in t.items() if v >= MIN_TURNOVER and float(frames[s]["close"].iloc[-1]) >= MIN_PRICE}
    order = sorted(t, key=lambda s: -t[s])
    return {s: i + 1 for i, s in enumerate(order)}


def replay(df: pd.DataFrame, signal_end: date) -> Optional[dict]:
    """Follow one trade bought at the open after the breakout week that ended on signal_end.

    Returns entry date/price, the exit level for next week, and exit date/price once a weekly close falls below the
    level (the sale is at the next session's open). None if there is no session after the signal yet.
    """
    d = df.assign(date=pd.to_datetime(df["date"])).sort_values("date").reset_index(drop=True)
    after = d.index[d["date"] > pd.Timestamp(signal_end)]
    if not len(after):
        return None
    i0 = after[0]
    entry = float(d["open"].iloc[i0]) if d["open"].iloc[i0] > 0 else float(d["close"].iloc[i0])
    w = weekly(d)
    sig_low = float(w.loc[w.index <= pd.Timestamp(signal_end), "low"].iloc[-1])
    level, peak = sig_low, entry
    held = w[w.index >= d["date"].iloc[i0]]
    out = {"entry_date": d["date"].iloc[i0].date(), "entry": entry, "signal_low": sig_low,
           "status": "OPEN", "exit_date": None, "exit_px": None, "why": None, "raised": []}
    for end, row in held.iterrows():
        if row["close"] < level:
            nxt = d.index[d["date"] > end]
            out.update(status="SOLD" if len(nxt) else "SELL", why="stop" if level == sig_low else "trail",
                       sell_week=end.date(), level=level)
            if len(nxt):
                out.update(exit_date=d["date"].iloc[nxt[0]].date(), exit_px=float(d["open"].iloc[nxt[0]]))
            out["close"] = float(row["close"])
            return out
        peak = max(peak, float(row["close"]))
        new = max(level, (1 - TRAIL) * peak)
        if new > level:
            out["raised"].append({"week": end.date(), "level": new})
        level = new
    out.update(level=level, close=float(d["close"].iloc[-1]))
    return out


def scan(frames: Dict[str, pd.DataFrame], nifty: pd.Series, as_of: date) -> List[dict]:
    """New buys for the week ending as_of: breakout this week, in the 201-1000 pool, ahead of Nifty."""
    rk = ranks(frames)
    n_ret = year_return(nifty, as_of)
    out = []
    for s, f in frames.items():
        r = rk.get(s)
        if r is None or not (RANK_FROM <= r <= RANK_TO) or n_ret is None:
            continue
        f = f[pd.to_datetime(f["date"]) <= pd.Timestamp(as_of)]
        w = weekly(f)
        if len(w) < MIN_WEEKS + 1 or w.index[-1].date() != as_of or not breakout_flags(w).iloc[-1]:
            continue
        s_ret = year_return(pd.Series(f["close"].to_numpy(float), index=pd.to_datetime(f["date"])), as_of)
        if s_ret is None or s_ret <= n_ret:
            continue
        out.append({"symbol": s, "rank": r, "turnover": turnover(f), "close": float(w["close"].iloc[-1]),
                    "prior_high": float(w["high"].iloc[-LOOKBACK_WEEKS - 1:-1].max()),
                    "stop": float(w["low"].iloc[-1]), "year_pct": s_ret * 100, "nifty_pct": n_ret * 100})
    out.sort(key=lambda x: x["rank"])
    return out
