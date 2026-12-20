#!/usr/bin/env python3
"""The evening's second Telegram post: a call option on each fresh swing buy, priced from NSE's F&O file.

The main post (scripts/fno_picks.py) goes out as soon as stock prices are in (~5:30 pm IST). NSE's F&O file
comes later (about 6:20-7:50 pm IST), so this runs separately and exits in seconds when there is nothing to do:
  * the main post for the latest day isn't out yet, or this day's option post was already handled;
  * it is already past 9:00 am IST on the day to act (the prices would be stale);
  * NSE's F&O file for that day isn't out yet: exit, a later run tries again.
When the file is out it posts the calls (if any qualify), logs them in api/fno_calls_log.json so later posts
can say when to sell them, and marks the payload calls_sent=True so it never posts twice.

  python scripts/fno_calls_post.py                 # from GitHub Actions (R2 + Telegram secrets)
  python scripts/fno_calls_post.py --payload f.json --dry-run   # print the message only
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date, datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from app import fno_options  # noqa: E402
import fno_picks as fp  # noqa: E402

logger = logging.getLogger("fno_calls_post")


def should_run(payload: dict, now) -> str:
    """'' when the option post is due, else the reason to skip."""
    if not payload or not payload.get("as_of"):
        return "no published payload"
    if not payload.get("telegram_sent"):
        return f"main post for {payload['as_of']} not sent yet"
    if payload.get("calls_sent") or payload.get("calls_status") not in ("pending", "send_failed"):
        return f"option post for {payload['as_of']} already handled ({payload.get('calls_status')})"
    act = datetime.combine(date.fromisoformat(payload["for_session"]), datetime.min.time(), fp.IST).replace(hour=9)
    if now >= act:
        return f"too late: past 9 am IST on {payload['for_session']}"
    return ""


def run(payload: dict, now, send: bool = True, log: list = None):
    """Returns (payload, log, message or None). Leaves calls_sent False only when the F&O file isn't out."""
    why = should_run(payload, now)
    if why:
        logger.info("Option post: skip — %s", why)
        return payload, log, None
    as_of = date.fromisoformat(payload["as_of"])
    calls, status = fno_options.calls_for(payload.get("longs") or [], as_of)
    payload["calls_status"] = status if (status != "ok" or calls) else "none_found"
    if status == "file_missing":
        logger.info("Option post: NSE F&O file for %s not out yet; a later run will try again", as_of)
        return payload, log, None
    msg = None
    if calls:
        msg = fp.build_option_message(payload, calls)
        if send:
            from app.telegram import _send
            if not _send(msg, parse_mode="HTML"):
                logger.error("Option post: Telegram send failed; will retry on the next run")
                payload["calls_status"] = "send_failed"
                return payload, log, msg
        log = fno_options.add_calls(log or [], calls, payload["as_of"])
    payload.update(calls=calls, calls_sent=True, calls_sent_at=now.isoformat(timespec="seconds"))
    logger.info("Option post for %s: %s, %d call(s)", payload["as_of"], payload["calls_status"], len(calls))
    return payload, log, msg


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--payload", help="read the payload from this file instead of R2")
    ap.add_argument("--dry-run", action="store_true", help="print the message; no send, no upload")
    a = ap.parse_args()

    now = fp._now_ist()
    if a.payload:
        with open(a.payload) as f:
            payload = json.load(f)
        log = []
    else:
        payload = fp._r2_get_json(fp.LATEST_KEY) or {}
        log = (fp._r2_get_json(fno_options.LOG_KEY) or {}).get("calls", [])

    payload, log, msg = run(payload, now, send=not a.dry_run, log=log)
    if msg:
        print(msg)
    if a.dry_run or a.payload or not payload.get("calls_sent"):
        return
    if msg:
        fp._r2_put_json(fno_options.LOG_KEY, {"updated": payload["as_of"], "calls": log})
    fp._r2_put_json(fp.LATEST_KEY, payload)
    fp._r2_put_json(f"api/fno_picks/{payload['as_of']}.json", payload)


if __name__ == "__main__":
    main()
