#!/usr/bin/env python3
"""Gate for the F&O picks workflow: should this run go ahead, and is today's data out?

Prints `go=true|false` to $GITHUB_OUTPUT (or stdout).
* go=false when the latest trading day's post was already sent (cheap exit for duplicate / late runs).
* When today is a trading day and it is after 4:30 pm IST, waits (polling every 3 min, up to --max-wait
  minutes) for NSE's F&O file for today, which comes out about 6:45-7:20 pm IST, so the calls are priced
  from today's close. Goes ahead after the wait either way: fno_picks.py holds the Telegram post until
  9 pm IST if the file is still missing, then sends without calls.

Standard library only, so it runs before the dependencies are installed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from app import nse_calendar  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
      "Referer": "https://www.nseindia.com/"}
FO_URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{d}_F_0000.csv.zip"
CDN = os.getenv("R2_PUBLIC_URL") or "https://trading-scanner.amarlalsingh1503.workers.dev"


def _out(go: bool, why: str) -> None:
    print(f"go={'true' if go else 'false'}  ({why})")
    path = os.getenv("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            f.write(f"go={'true' if go else 'false'}\n")


def _head_ok(url: str) -> bool:
    try:
        req = urllib.request.Request(url, headers=UA, method="HEAD")
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status == 200
    except Exception:
        return False


def _latest_payload() -> dict:
    try:
        req = urllib.request.Request(f"{CDN.rstrip('/')}/api/fno_picks.json?t={int(time.time())}", headers=UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"could not read the published payload: {e}")
        return {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-wait", type=float, default=80, help="minutes to wait for today's F&O file")
    ap.add_argument("--force", action="store_true", help="go ahead even if already sent")
    a = ap.parse_args()

    now = datetime.now(IST)
    today = now.date()
    data_day = today if nse_calendar.is_trading_day(today) and now.hour * 60 + now.minute >= 16 * 60 + 30 \
        else nse_calendar.prev_session(today)

    if not a.force:
        p = _latest_payload()
        if p.get("as_of") and p["as_of"] >= data_day.isoformat() and p.get("telegram_sent"):
            return _out(False, f"post for {p['as_of']} already sent")

    if data_day == today:
        url = FO_URL.format(d=today.strftime("%Y%m%d"))
        deadline = time.monotonic() + a.max_wait * 60
        while not _head_ok(url):
            if time.monotonic() + 180 > deadline:
                return _out(True, f"F&O file for {today} still missing after {a.max_wait:g} min; going ahead")
            print(f"{datetime.now(IST):%H:%M} IST: F&O file for {today} not out yet; checking again in 3 min")
            sys.stdout.flush()
            time.sleep(180)
        return _out(True, f"F&O file for {today} is out")
    return _out(True, f"data day {data_day} (not waiting)")


if __name__ == "__main__":
    main()
