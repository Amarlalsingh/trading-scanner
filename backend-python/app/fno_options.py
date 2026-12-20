"""Call option for each daily buy, from NSE's end-of-day F&O file, and the log that says when to sell it.

Rules (from the 2011-2026 research, ~5% out-of-the-money calls did best for return per unit of risk):
* strike: the traded strike closest to 5% above today's close (at least 3% above);
* expiry: the nearest monthly expiry at least 15 calendar days away;
* size: one lot, and only when a lot costs at most 10% of a daily-buy slot (a slot is 5% of capital),
  so the capital needed is 200 x the lot cost;
* exit: when the stock gets a SELL, or 2 trading days before expiry (stock options settle by delivery).
"""
from __future__ import annotations

import io
import logging
import math
import os
import time
import urllib.request
import zipfile
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

import pandas as pd

from app import nse_calendar

logger = logging.getLogger(__name__)

URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{d}_F_0000.csv.zip"
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
           "Accept": "*/*", "Referer": "https://www.nseindia.com/"}
OTM = 0.05
MIN_OTM = 0.03
MIN_DTE = 15
EXIT_DAYS_BEFORE = 2
CAPITAL_PER_LOT_COST = 200      # lot <= 10% of a slot, slot = 5% of capital
LOG_KEY = "api/fno_calls_log.json"
COLS = {"TckrSymb": "symbol", "XpryDt": "expiry", "StrkPric": "strike", "ClsPric": "close", "SttlmPric": "settle",
        "TtlTradgVol": "vol", "OpnIntrst": "oi", "NewBrdLotQty": "lot", "UndrlygPric": "underlying"}


def _parse(raw: bytes, d: date) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        name = [n for n in z.namelist() if n.endswith(".csv")][0]
        df = pd.read_csv(io.BytesIO(z.read(name)), usecols=["FinInstrmTp", "OptnTp", *COLS])
    df = df[(df.FinInstrmTp == "STO") & (df.OptnTp == "CE")].rename(columns=COLS)
    df["expiry"] = pd.to_datetime(df["expiry"]).dt.date
    df["bhav_date"] = d
    return df[list(COLS.values()) + ["bhav_date"]].reset_index(drop=True)


def _fetch_one(d: date) -> Optional[pd.DataFrame]:
    key = d.strftime("%Y%m%d")
    try:
        local = os.getenv("FNO_BHAV_DIR")   # tests / research: read fo_YYYYMMDD.zip from a folder
        if local:
            p = os.path.join(local, f"fo_{key}.zip")
            if os.path.exists(p):
                with open(p, "rb") as f:
                    return _parse(f.read(), d)
            return None
        req = urllib.request.Request(URL.format(d=key), headers=HEADERS)
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
        if raw[:2] == b"PK":
            return _parse(raw, d)
    except Exception as e:  # 404 until NSE publishes it (about 6:45-7:20 pm IST), blocks
        logger.info("F&O file %s not available: %s", key, e)
    return None


def fetch_calls(as_of: date, wait_min: Optional[float] = None) -> Optional[pd.DataFrame]:
    """Stock call options from NSE's F&O file for as_of itself. An older file is never used: its premiums
    would be a day out of date. If the file isn't out yet, poll for up to wait_min minutes
    (env FNO_BHAV_WAIT_MIN, default 0), then give up and return None."""
    if wait_min is None:
        wait_min = float(os.getenv("FNO_BHAV_WAIT_MIN", "0") or 0)
    deadline = time.monotonic() + wait_min * 60
    while True:
        df = _fetch_one(as_of)
        if df is not None:
            return df
        if time.monotonic() + 180 > deadline:
            break
        logger.info("F&O file for %s not out yet; retrying in 3 min", as_of)
        time.sleep(180)
    logger.warning("NSE F&O file for %s not available; calls skipped", as_of)
    return None


def _minus_trading_days(d: date, n: int) -> date:
    return nse_calendar.minus_sessions(d, n)


RATE = 0.065


def _bs_call(S: float, K: float, T: float, v: float) -> float:
    if T <= 0 or v <= 0:
        return max(S - K, 0.0)
    d1 = (math.log(S / K) + (RATE + v * v / 2) * T) / (v * math.sqrt(T))
    n = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    return S * n(d1) - K * math.exp(-RATE * T) * n(d1 - v * math.sqrt(T))


def _implied_vol(P: float, S: float, K: float, T: float) -> Optional[float]:
    lo, hi = 0.01, 4.0
    if not (_bs_call(S, K, T, lo) < P < _bs_call(S, K, T, hi)):
        return None
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _bs_call(S, K, T, mid) < P else (lo, mid)
    return (lo + hi) / 2


def call_stop(premium: float, close: float, strike: float, expiry: date, as_of: date, stock_sl: float) -> Optional[float]:
    """The call's price if the stock fell to its own SL now, at today's implied volatility: the call's stop-loss.
    Rounded to the 5-paise tick; None when it can't be worked out."""
    T = (expiry - as_of).days / 365
    v = _implied_vol(premium, close, strike, T)
    if v is None or not stock_sl or stock_sl >= close:
        return None
    px = math.floor(_bs_call(stock_sl, strike, T, v) * 20) / 20
    return px if 0 < px < premium else None


def pick_call(calls: pd.DataFrame, symbol: str, close: float, as_of: date,
              stock_sl: Optional[float] = None) -> Optional[dict]:
    x = calls[calls.symbol == symbol]
    if x.empty or not close:
        return None
    exps = sorted(e for e in x.expiry.unique() if (e - as_of).days >= MIN_DTE)
    if not exps:
        return None
    ex = exps[0]
    x = x[(x.expiry == ex) & (x.strike >= close * (1 + MIN_OTM)) & (x.vol > 0) & (x.oi > 0) & (x.close > 0)]
    if x.empty:
        return None
    r = x.loc[(x.strike - close * (1 + OTM)).abs().idxmin()]
    lot, prem = int(r.lot), float(r.close)
    cost = prem * lot
    return {
        "symbol": symbol, "strike": float(r.strike), "expiry": ex.isoformat(),
        "contract": f"{symbol} {r.strike:g} CE {ex.strftime('%d %b').lstrip('0')}",
        "premium": round(prem, 2), "lot": lot, "lot_cost": round(cost),
        "min_capital": round(cost * CAPITAL_PER_LOT_COST, -4),
        "otm_pct": round(float(r.strike / close - 1) * 100, 1),
        "sell_by": _minus_trading_days(ex, EXIT_DAYS_BEFORE).isoformat(),
        "price_date": r.bhav_date.isoformat(), "vol": int(r.vol), "oi": int(r.oi),
        "sl_premium": call_stop(prem, close, float(r.strike), ex, as_of, stock_sl) if stock_sl else None,
    }


def calls_for(longs: List[dict], as_of: date) -> Tuple[List[dict], str]:
    """One call per fresh daily buy (repeats already have theirs), and a status:
    "ok", "no_buys", "off" (FNO_CALLS=0) or "file_missing" (NSE's F&O file for as_of isn't out)."""
    fresh = [p for p in longs if not p.get("repeat")]
    if os.getenv("FNO_CALLS", "1") == "0":
        return [], "off"
    if not fresh:
        return [], "no_buys"
    calls = fetch_calls(as_of)
    if calls is None:
        return [], "file_missing"
    out = []
    for p in fresh:
        plan = p.get("plan") or {}
        c = pick_call(calls, p["symbol"], plan.get("entry") or p["context"]["close"], as_of, plan.get("stop"))
        if c:
            c["rank"] = p["rank"]
            out.append(c)
    return out, "ok"


def close_calls(log: List[dict], payload: dict) -> Tuple[List[dict], Dict[str, List[dict]]]:
    """Which posted calls to sell at the next open: the stock got a SELL today, or the call is within
    2 trading days of expiry. Marks them CLOSED in the log (saved only if the post goes out)."""
    pos = payload.get("positions") or {}
    sold = {p["symbol"] for p in (pos.get("sell") or []) + (pos.get("stopped") or [])}
    nxt = date.fromisoformat(payload["for_session"])
    with_stock, expiring = [], []
    for e in log:
        if e.get("status") != "OPEN":
            continue
        if e["symbol"] in sold:
            e.update(status="CLOSED", closed_on=payload["as_of"], why="stock sell")
            with_stock.append(e)
        elif date.fromisoformat(e["sell_by"]) <= nxt:
            e.update(status="CLOSED", closed_on=payload["as_of"], why="expiry near")
            expiring.append(e)
    return log, {"with_stock": with_stock, "expiring": expiring}


def add_calls(log: List[dict], calls: List[dict], as_of: str) -> List[dict]:
    """Log newly posted calls (one open entry per symbol and expiry)."""
    have = {(e["symbol"], e["expiry"]) for e in log if e.get("status") == "OPEN"}
    for c in calls:
        if (c["symbol"], c["expiry"]) not in have:
            log.append({**c, "posted_on": as_of, "status": "OPEN"})
    return log[-300:]


def update_log(log: List[dict], payload: dict) -> Tuple[List[dict], Dict[str, List[dict]]]:
    """close_calls then add_calls for payload["calls"] (one-step form, used by tests and research)."""
    log, alerts = close_calls(log, payload)
    return add_calls(log, payload.get("calls") or [], payload["as_of"]), alerts
