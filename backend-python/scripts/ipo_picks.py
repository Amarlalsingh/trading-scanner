#!/usr/bin/env python3
"""Daily IPO picks: apply app/ipo_rules.py to every stock listed on NSE in the last few years.

Runs in fno-picks.yml after the main post, on the same EOD2 data (which holds every NSE stock).

Outputs
  * R2 CDN:   api/ipo_picks.json, read by the site's /ipo page; plus fresh candles for the stocks listed on it,
              because the site's other non-F&O charts are only refreshed on Saturdays
  * Telegram: one post when there is something to do (buy, sell half, sell, or raise a stop-loss).
              OFF unless the environment has IPO_TELEGRAM=1.
              Sells and stop changes are posted only for stocks whose BUY we posted (payload["telegram"]["posted"]).

  python scripts/ipo_picks.py                                   # from GitHub Actions
  python scripts/ipo_picks.py --csv-dir DIR --equity-list EQUITY_L.csv --dry-run   # print only
"""
from __future__ import annotations

import argparse
import html
import io
import json
import logging
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from app import ipo_rules, nse_calendar  # noqa: E402
import fno_picks as fp  # noqa: E402

logger = logging.getLogger("ipo_picks")

KEY = "api/ipo_picks.json"
LIST_KEY = "api/ipo_equity_list.json"        # last good copy of NSE's list, used when the download fails
EQUITY_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
LOOKBACK_YEARS = 5                           # 3 years on watch plus the longest trades
NEAR_PCT = 10.0                              # "close to breaking out" on the site
CLOSED_SHOWN = 90                            # days a closed trade stays on the site
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}


# ── Data ──────────────────────────────────────────────────────────────────────

def parse_equity_list(text: str) -> Dict[str, dict]:
    df = pd.read_csv(io.StringIO(text))
    df.columns = [c.strip().upper() for c in df.columns]
    when = pd.to_datetime(df["DATE OF LISTING"].astype(str).str.strip(), format="%d-%b-%Y", errors="coerce")
    return {str(s).strip(): {"name": str(n).strip(), "listed": d.date(), "series": str(x).strip()}
            for s, n, x, d in zip(df["SYMBOL"], df["NAME OF COMPANY"], df["SERIES"], when) if pd.notna(d)}


def equity_list(path: Optional[str] = None, r2: bool = True) -> Dict[str, dict]:
    if path:
        with open(path) as f:
            return parse_equity_list(f.read())
    try:
        with urllib.request.urlopen(urllib.request.Request(EQUITY_URL, headers=UA), timeout=30) as r:
            info = parse_equity_list(r.read().decode("latin-1"))
        if len(info) < 1000:
            raise ValueError(f"only {len(info)} rows")
        if r2:
            fp._r2_put_json(LIST_KEY, {s: {**v, "listed": v["listed"].isoformat()} for s, v in info.items()})
        return info
    except Exception as e:
        logger.warning("NSE equity list not available (%s); using the last saved copy", e)
        saved = (fp._r2_get_json(LIST_KEY) if r2 else None) or {}
        return {s: {**v, "listed": date.fromisoformat(v["listed"])} for s, v in saved.items()}


def load_prev() -> Optional[dict]:
    """The published payload, None if there has never been one. Any other failure raises: it holds the record of
    which buys we posted, so carrying on without it would lose their sell and stop-loss posts."""
    from app.r2_storage import BUCKET, get_r2_client
    try:
        return json.loads(get_r2_client().get_object(Bucket=BUCKET, Key=KEY)["Body"].read())
    except Exception as e:
        if (getattr(e, "response", None) or {}).get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            return None
        raise


# ── Payload ───────────────────────────────────────────────────────────────────

def _iso(v):
    return v.isoformat() if isinstance(v, date) else v


def _pack(r: dict) -> dict:
    px = ("close", "base_high", "base_low", "signal_close", "entry", "stop", "t1", "t2", "exit_px")
    out = {k: (fp._round(v) if k in px else round(v, 1) if k.endswith("_pct") else _iso(v))
           for k, v in r.items() if k not in ("events", "turnover", "bars")}
    if "events" in r:
        out["events"] = [{k: (round(v, 2) if isinstance(v, float) else _iso(v)) for k, v in e.items()} for e in r["events"]]
    return out


def compute(frames: Dict[str, pd.DataFrame], info: Dict[str, dict], posted=()) -> dict:
    last = pd.Series([pd.to_datetime(f["date"].iloc[-1]).date() for f in frames.values()])
    if last.empty:
        raise RuntimeError("no price data for recent listings")
    as_of = last.mode().max()
    rows = ipo_rules.scan(frames, info, as_of, posted)
    # A trade is open or closed only if we posted its BUY. Older breakouts are left out: nobody was told to buy them.
    by = lambda st: [r for r in rows if r["status"] == st and (st not in ("OPEN", "CLOSED") or r["symbol"] in posted)]
    recent = as_of - timedelta(days=CLOSED_SHOWN)
    watch = [r for r in by("WATCH") if r["turnover"] >= ipo_rules.MIN_TURNOVER and r["close"] >= ipo_rules.MIN_PRICE]
    watch.sort(key=lambda r: r["to_go_pct"])
    return {
        "as_of": as_of.isoformat(), "for_session": nse_calendar.next_session(as_of).isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "scanned": len(rows),
        "buys": [_pack(r) for r in by("BUY")],
        "near": [_pack(r) for r in watch if r["to_go_pct"] <= NEAR_PCT],
        "watch": [_pack(r) for r in watch if r["to_go_pct"] > NEAR_PCT],
        "base": [_pack(r) for r in sorted(by("BASE"), key=lambda r: r["listed"], reverse=True)],
        "open": [_pack(r) for r in sorted(by("OPEN"), key=lambda r: r["entry_date"], reverse=True)],
        "closed": [_pack(r) for r in sorted(by("CLOSED"), key=lambda r: r["exit_date"], reverse=True) if r["exit_date"] >= recent],
    }


# ── Telegram ──────────────────────────────────────────────────────────────────

def todo(payload: dict) -> dict:
    """What people who follow our posts must do next: events since the last post, for stocks we posted, and new buys."""
    tg = payload.get("telegram") or {}
    posted, since = tg.get("posted") or {}, tg.get("last_as_of") or ""
    out = {"buy": payload["buys"], "sell": [], "half": [], "raise": []}
    for r in payload["open"] + payload["closed"]:
        if r["symbol"] not in posted:
            continue
        new = [e for e in r.get("events") or [] if e["date"] > since]
        if r["status"] == "CLOSED":
            if any(e["what"] in ("stop", "target") for e in new):
                out["sell"].append(r)
            continue
        if any(e["what"] == "half" for e in new):
            out["half"].append(r)
        if any(e["what"] == "raise" for e in new):
            out["raise"].append(r)
    return out


def _px(x: float) -> str:
    """Order prices need the paise: a stop one tick under the low must not be rounded up to the low."""
    return f"₹{x:,.2f}"


def build_message(payload: dict) -> Optional[str]:
    """One self-contained post, or None when there is nothing to do. Assumes the reader has not seen the site."""
    t = todo(payload)
    act = datetime.fromisoformat(payload["for_session"])
    tag = lambda r: f"<b>{fp._tag(r['symbol'])}</b>"
    blocks: List[List[str]] = []
    if t["sell"] or t["half"]:
        b = ["⛔ <b>SELL</b>"]
        for r in t["sell"]:
            left = " the half you still hold" if r["half_sold"] else ""
            if r["why"] == "stop":
                b.append(f"{fp._mark(r['ret_pct'])} {tag(r)} {fp._pc(r['ret_pct'])} · stop-loss hit. If your GTT didn't sell it, sell{left} at the open.")
            else:
                b.append(f"✅ {tag(r)} {fp._pc(r['ret_pct'])} · second target reached. If your sell order didn't fill, sell what you still hold at the open.")
        for r in t["half"]:
            b.append(f"✅ {tag(r)} · first target reached. If your sell order didn't fill, sell half at the open. Keep the other half.")
        blocks.append(b)
    if t["raise"]:
        b = ["🔧 <b>MOVE YOUR STOP-LOSS UP</b>"]
        b += [f"{tag(r)} · new SL {_px(r['stop'])}. Change your GTT before the open." for r in t["raise"]]
        blocks.append(b)
    if t["buy"]:
        b = ["🛒 <b>BUY · NEW IPO BREAKOUT</b>"]
        for r in t["buy"]:
            if len(b) > 1:
                b.append("")
            e, listed = r["entry"], date.fromisoformat(r["listed"])
            b += [f"{tag(r)} ~{fp._rs(e)} · {html.escape(r['name'])}",
                  f"SL {_px(r['stop'])} ({(1 - r['stop'] / e) * 100:.0f}% below)",
                  f"Sell half at {fp._rs(e * ipo_rules.T1)}, the rest at {fp._rs(e * ipo_rules.T2)}",
                  f"Listed {listed.day} {listed:%b %Y}. Closed above the high of its first 3 weeks ({fp._rs(r['base_high'])}) for the first time."]
        b += ["", "Right after buying, set a GTT stop-loss at the SL. If the stock opens below its SL, don't buy it. "
                  "We'll post when to move the SL up or sell."]
        blocks.append(b)
    if not blocks:
        return None
    head = [f"🆕 <b>IPO PICKS · {act.strftime('%a %d %b').upper()}</b> · act at the 9:15 am open"]
    if payload.get("late"):
        d = date.fromisoformat(payload["as_of"])
        head = [f"🆕 <b>IPO PICKS · {act.strftime('%a %d %b').upper()}</b> · ⚠️ sent late, after the 9:15 am open",
                f"Prices are from {d.strftime('%a %d %b')}'s close. Check the live price before you act."]
    head.append("Recently listed stocks. Separate from today's F&amp;O picks post.")
    return "\n\n".join("\n".join(b) for b in [head] + blocks) + "\n\n<i>IPO stocks are high risk · not investment advice</i>"


# ── Publish ───────────────────────────────────────────────────────────────────

def telegram_on() -> bool:
    return os.getenv("IPO_TELEGRAM", "").strip() == "1"


def post(payload: dict, prev: Optional[dict], send, now: datetime, enabled: bool) -> dict:
    """Carry the posting record forward and send at most one post per trading date. Never sends when not enabled."""
    tg = dict((prev or {}).get("telegram") or {})
    tg.setdefault("posted", {})
    payload["telegram"] = tg
    if not enabled:
        logger.info("IPO Telegram posts are off (IPO_TELEGRAM is not 1)")
        return payload
    if tg.get("last_as_of", "") >= payload["as_of"]:
        logger.info("IPO post for %s already handled", payload["as_of"])
        return payload
    age = (now.date() - date.fromisoformat(payload["as_of"])).days
    if age > fp.MAX_STALE_DAYS:
        logger.warning("IPO data is %d days old; not posting", age)
        return payload
    act = datetime.combine(date.fromisoformat(payload["for_session"]), datetime.min.time(), fp.IST).replace(hour=9, minute=15)
    payload["late"] = now >= act
    msg = build_message(payload)
    if msg and not send(msg):
        logger.error("IPO post failed to send; a later run will try again")
        payload["telegram_failed"] = True      # tells fno_gate.py to run this again tonight
        return payload
    for r in payload["buys"] if msg else []:
        tg["posted"][r["symbol"]] = payload["as_of"]
    tg["last_as_of"] = payload["as_of"]
    logger.info("IPO post for %s: %s", payload["as_of"], "sent" if msg else "nothing to do")
    return payload


def upload_candles(payload: dict, frames: Dict[str, pd.DataFrame]) -> None:
    from app.ingest import _upload_r2
    syms = {r["symbol"] for k in ("buys", "near", "watch", "base", "open", "closed") for r in payload[k]}
    for s in sorted(syms):
        _upload_r2(s, frames[s])
    logger.info("Uploaded candles for %d IPO stocks", len(syms))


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
    info = equity_list(a.equity_list, r2=r2)
    cut = date.today() - timedelta(days=365 * LOOKBACK_YEARS)
    posted = set(((prev or {}).get("telegram") or {}).get("posted") or {})
    syms = sorted(s for s, v in info.items() if v["listed"] >= cut or s in posted)
    frames = fp.load_csv_dir(a.csv_dir, syms) if a.csv_dir else fp.load_eod2(syms)
    frames = {s: f for s, f in frames.items() if len(f)}
    logger.info("Loaded %d of %d stocks listed since %s", len(frames), len(syms), cut)
    payload = compute(frames, info, posted)
    if prev and prev["as_of"] > payload["as_of"]:
        logger.warning("Data ends %s, older than the published %s; nothing changed", payload["as_of"], prev["as_of"])
        return

    if a.dry_run:
        payload["telegram"] = {"posted": {}}
        print(build_message(payload) or "(nothing to post)")
    else:
        from app.telegram import _send
        payload = post(payload, prev, lambda m: _send(m, parse_mode="HTML"), datetime.now(fp.IST), telegram_on())
        if r2:
            fp._r2_put_json(KEY, payload)      # first: this holds the record of what was posted
            upload_candles(payload, frames)
            upload_cache_version()
    if a.out:
        with open(a.out, "w") as f:
            json.dump(payload, f, indent=1, default=str)
    logger.info("IPO picks as of %s: %s", payload["as_of"], {k: len(payload[k]) for k in ("buys", "near", "watch", "base", "open", "closed")})


if __name__ == "__main__":
    main()
