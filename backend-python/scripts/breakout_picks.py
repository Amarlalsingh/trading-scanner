#!/usr/bin/env python3
"""Weekly breakout list for smaller NSE stocks: app/weekly_breakouts.py applied on the week's last trading evening.

Runs in fno-picks.yml when fno_gate.py says it is due, on the same EOD2 data as the IPO list (every NSE stock).

Outputs
  * R2 CDN:   api/breakout_picks.json: this week's list and the record of which buys we posted
  * Telegram: one post a week (buy / sell / new exit levels). OFF unless the environment has BREAKOUT_TELEGRAM=1.
              Sells and exit levels are posted only for stocks whose BUY we posted (payload["telegram"]["posted"]).

  python scripts/breakout_picks.py                                              # from GitHub Actions
  python scripts/breakout_picks.py --csv-dir DIR --equity-list LIST --dry-run   # print only
"""
from __future__ import annotations

import argparse
import io
import json
import logging
import os
import sys
import time
import urllib.request
from datetime import date, datetime, timezone
from typing import Dict, List, Optional

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from app import nse_calendar, weekly_breakouts as wb  # noqa: E402
import fno_picks as fp  # noqa: E402
import ipo_picks  # noqa: E402

logger = logging.getLogger("breakout_picks")

KEY = "api/breakout_picks.json"
MAX_BUYS = 20               # most traded first; a busy week has 30+
NIFTY_PATH = "indices/nifty-50.csv"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}


def week_end(day: date) -> bool:
    return nse_calendar.next_session(day).isocalendar()[:2] != day.isocalendar()[:2]


def load_nifty() -> pd.Series:
    base = (os.getenv("R2_PUBLIC_URL") or "").strip() or "https://trading-scanner.amarlalsingh1503.workers.dev"
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{base.rstrip('/')}/{NIFTY_PATH}", headers=UA), timeout=30) as r:
                df = pd.read_csv(io.StringIO(r.read().decode()))
            break
        except Exception as e:
            if attempt == 2:
                raise
            logger.warning("Nifty prices not available (%s); trying again", e)
            time.sleep(10)
    df.columns = [c.strip().lower() for c in df.columns]
    return pd.Series(df["close"].to_numpy(float), index=pd.to_datetime(df["date"])).sort_index()


def load_prev() -> Optional[dict]:
    """The published payload, None if there has never been one. Other failures raise: it holds the posting record."""
    from app.r2_storage import BUCKET, get_r2_client
    try:
        return json.loads(get_r2_client().get_object(Bucket=BUCKET, Key=KEY)["Body"].read())
    except Exception as e:
        if (getattr(e, "response", None) or {}).get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            return None
        raise


# ── Payload ───────────────────────────────────────────────────────────────────

def _r(v):
    return fp._round(v) if isinstance(v, float) else v.isoformat() if isinstance(v, date) else v


def compute(frames: Dict[str, pd.DataFrame], nifty: pd.Series, info: Dict[str, dict], posted: Dict[str, str]) -> dict:
    as_of = pd.Series([pd.to_datetime(f["date"].iloc[-1]).date() for f in frames.values()]).mode().max()
    trades = []
    for s, sig in sorted(posted.items()):
        if s not in frames:
            logger.warning("%s: posted but no price data", s)
            continue
        t = wb.replay(frames[s], date.fromisoformat(sig))
        if t:
            trades.append({"symbol": s, "signal_week": sig, **{k: _r(v) for k, v in t.items() if k != "raised"},
                           "ret_pct": round((t["close"] / t["entry"] - 1) * 100, 1),
                           "prev_level": _r(next((x["level"] for x in reversed(t["raised"]) if x["week"] < as_of),
                                                 t["signal_low"]))})
    held = {t["symbol"] for t in trades if t["status"] == "OPEN"}
    buys = [b for b in wb.scan(frames, nifty, as_of) if b["symbol"] not in held] if week_end(as_of) else []
    for b in buys:
        b["name"] = (info.get(b["symbol"]) or {}).get("name", "")
    return {
        "as_of": as_of.isoformat(), "for_session": nse_calendar.next_session(as_of).isoformat(),
        "week_end": week_end(as_of), "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scanned": len(frames), "found": len(buys),
        "buys": [{k: _r(v) for k, v in b.items()} for b in buys[:MAX_BUYS]],
        "open": [t for t in trades if t["status"] == "OPEN"],
        "sell": [t for t in trades if t["status"] in ("SELL", "SOLD") and t.get("sell_week") == as_of.isoformat()],
    }


# ── Telegram ──────────────────────────────────────────────────────────────────

def build_messages(payload: dict) -> List[str]:
    """Self-contained weekly post (split if long), or [] when there is nothing to say."""
    act = datetime.fromisoformat(payload["for_session"])
    tag = lambda s: f"<b>{fp._tag(s)}</b>"
    blocks: List[List[str]] = []
    if payload["sell"]:
        b = ["⛔ <b>SELL at the open</b>"]
        for t in payload["sell"]:
            why = "below the breakout week's low" if t["why"] == "stop" else "15% under its best weekly close"
            b.append(f"{fp._mark(t['ret_pct'])} {tag(t['symbol'])} {fp._pc(t['ret_pct'])} · the week closed at "
                     f"{fp._rs(t['close'])}, under its exit level {fp._rs(t['level'])} ({why})")
        blocks.append(b)
    if payload["buys"]:
        n, shown = payload["found"], len(payload["buys"])
        b = ["🛒 <b>BUY · new 52-week high</b>"]
        b += [f"{tag(x['symbol'])} {fp._rs(x['close'])} · exit below {fp._rs(x['stop'])} "
              f"({(1 - x['stop'] / x['close']) * 100:.0f}% under)" for x in payload["buys"]]
        if n > shown:
            b.append(f"<i>{shown} of {n} this week: the most traded.</i>")
        b += ["", "These closed the week above their highest price of the past year and have done better than "
                  "Nifty over that year. Buy at the open. If one opens below its exit level, skip it."]
        blocks.append(b)
    if payload["open"]:
        b = ["📋 <b>HOLDING · sell if this week closes below</b> (⬆️ raised this week)"]
        for t in sorted(payload["open"], key=lambda t: t["symbol"]):
            up = " ⬆️" if t["level"] > (t["prev_level"] or 0) + 1e-9 else ""
            b.append(f"{tag(t['symbol'])} {fp._rs(t['level'])}{up} · now {fp._rs(t['close'])}")
        blocks.append(b)
    if not blocks:
        return []
    when = act.strftime("%a %d %b").upper()
    head = [f"📈 <b>WEEKLY BREAKOUTS · {when}</b> · act at the 9:15 am open"]
    if payload.get("late"):
        head = [f"📈 <b>WEEKLY BREAKOUTS · {when}</b> · ⚠️ sent late, after the 9:15 am open",
                "Prices are from last week's close. Check the live price before you act."]
    head.append("Smaller stocks, outside the 200 most traded. One post a week, separate from the daily F&amp;O picks.")
    rules = ["ℹ️ We check only each week's last close: when a week closes below the exit level, sell at the next open. "
             "The level starts at the breakout week's low and is raised each week to 15% under the best weekly "
             "close since buying. Don't use an intraday stop-loss: dips during the week don't count."]
    foot = "<i>Smaller stocks are high risk · not investment advice</i>"
    return fp._pack([head] + blocks + [rules, [foot]])


# ── Publish ───────────────────────────────────────────────────────────────────

def telegram_on() -> bool:
    return os.getenv("BREAKOUT_TELEGRAM", "").strip() == "1"


def post(payload: dict, prev: Optional[dict], send, now: datetime, enabled: bool) -> dict:
    """Carry the posting record forward; send at most one post per week. Never sends when not enabled."""
    tg = dict((prev or {}).get("telegram") or {})
    tg.setdefault("posted", {})
    tg.setdefault("closed", [])
    payload["telegram"] = tg
    if not enabled:
        logger.info("Breakout Telegram posts are off (BREAKOUT_TELEGRAM is not 1)")
        return payload
    if not payload["week_end"]:
        logger.info("%s is not the last trading day of its week; no post", payload["as_of"])
        return payload
    if tg.get("last_as_of", "") >= payload["as_of"]:
        logger.info("Breakout post for %s already handled", payload["as_of"])
        return payload
    age = (now.date() - date.fromisoformat(payload["as_of"])).days
    if age > fp.MAX_STALE_DAYS:
        logger.warning("Data is %d days old; not posting", age)
        return payload
    act = datetime.combine(date.fromisoformat(payload["for_session"]), datetime.min.time(), fp.IST).replace(hour=9, minute=15)
    payload["late"] = now >= act
    msgs = build_messages(payload)
    for m in msgs:
        if not send(m):
            logger.error("Breakout post failed to send; a later run will try again")
            payload["telegram_failed"] = True      # tells fno_gate.py to run this again
            return payload
    if msgs:
        for t in payload["sell"]:
            tg["posted"].pop(t["symbol"], None)
            tg["closed"].append({k: t.get(k) for k in ("symbol", "signal_week", "entry_date", "entry", "sell_week",
                                                        "level", "close", "ret_pct", "why")})
        for b in payload["buys"]:
            tg["posted"][b["symbol"]] = payload["as_of"]
    tg["last_as_of"] = payload["as_of"]
    logger.info("Breakout post for %s: %s", payload["as_of"], f"sent ({len(msgs)} message(s))" if msgs else "nothing to do")
    return payload


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv-dir", help="read SYMBOL.csv files from here instead of EOD2")
    ap.add_argument("--equity-list", help="local copy of NSE's EQUITY_L.csv")
    ap.add_argument("--dry-run", action="store_true", help="print the post; no upload, no send")
    ap.add_argument("--out")
    a = ap.parse_args()

    from app.r2_storage import ACCESS_KEY, upload_cache_version
    r2 = bool(ACCESS_KEY) and not a.dry_run
    prev = load_prev() if r2 else None
    info = ipo_picks.equity_list(a.equity_list, r2=r2)
    posted = dict(((prev or {}).get("telegram") or {}).get("posted") or {})
    syms = sorted(set(info) | set(posted))
    frames = fp.load_csv_dir(a.csv_dir, syms) if a.csv_dir else fp.load_eod2(syms)
    frames = {s: f for s, f in frames.items() if len(f)}
    logger.info("Loaded %d of %d stocks", len(frames), len(syms))
    payload = compute(frames, load_nifty(), info, posted)
    if prev and prev["as_of"] > payload["as_of"]:
        logger.warning("Data ends %s, older than the published %s; nothing changed", payload["as_of"], prev["as_of"])
        return
    if a.dry_run:
        print("\n\n----- next message -----\n\n".join(build_messages(payload)) or "(nothing to post)")
    else:
        from app.telegram import _send
        payload = post(payload, prev, lambda m: _send(m, parse_mode="HTML"), datetime.now(fp.IST), telegram_on())
        if r2:
            fp._r2_put_json(KEY, payload)
            upload_cache_version()
    if a.out:
        with open(a.out, "w") as f:
            json.dump(payload, f, indent=1, default=str)
    logger.info("Weekly breakouts as of %s: %d found, %d listed, %d open, %d to sell", payload["as_of"],
                payload["found"], len(payload["buys"]), len(payload["open"]), len(payload["sell"]))


if __name__ == "__main__":
    main()
