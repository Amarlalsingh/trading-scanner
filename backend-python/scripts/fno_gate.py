#!/usr/bin/env python3
"""First step of the F&O picks workflow: decide in a few seconds what this run needs to do, so runs with
nothing to do cost under a minute of GitHub Actions time. It never waits for data; a later trigger retries.

Writes to $GITHUB_OUTPUT (and prints):
  picks=true  the main post for the latest trading day isn't out and NSE's stock file for it is
  calls=true  the option post may be due: the main post is out (or is being made in this run), the option post
              isn't, it is before 9 am IST on the day to act, and NSE's F&O file for that day is out
  ipo=true    the IPO list on the site (scripts/ipo_picks.py) is older than the latest trading day and the stock
              file is out
  results=true  today's list of upcoming company results (scripts/results_post.py) hasn't been made yet
  breakout=true  the weekly breakout list (scripts/breakout_picks.py) is due: the latest trading day is the last of its
              week, that week's list hasn't been made, and the stock file is out
  any=true    any of the above

NSE publishes the stock file about 4:35 pm IST and the F&O file about 6:20-7:50 pm IST.
Standard library only, so it runs before any dependencies are installed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from app import nse_calendar  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
      "Referer": "https://www.nseindia.com/"}
CM_URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{d}_F_0000.csv.zip"
FO_URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_{d}_F_0000.csv.zip"
CDN = (os.getenv("R2_PUBLIC_URL") or "").strip() or "https://trading-scanner.amarlalsingh1503.workers.dev"
STOCK_FILE_AFTER = (16, 40)   # IST; before this, today's data can't be in yet
RESULTS_AFTER = (17, 0)       # IST; companies announce result dates through the day


def head_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA, method="HEAD"), timeout=20) as r:
            return r.status == 200
    except Exception:
        return False


def latest_payload(key: str = "api/fno_picks.json") -> dict:
    try:
        req = urllib.request.Request(f"{CDN.rstrip('/')}/{key}?t={int(time.time())}", headers=UA)
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())
    except Exception as e:
        print(f"could not read {key}: {e}")
        return {}


def ipo_date(payload: dict) -> str:
    """Date of the published IPO list; '' (make it again) if there is none or its Telegram post failed to send."""
    return "" if payload.get("telegram_failed") else payload.get("as_of", "")


def results_day(state: dict) -> str:
    """Day the results list was last made; '' (make it again) if there is none or its Telegram post failed to send."""
    return "" if state.get("failed") else state.get("date", "")


def week_end(day: date) -> bool:
    """Is this trading day the last one of its week (the next session falls in a later week)?"""
    return nse_calendar.next_session(day).isocalendar()[:2] != day.isocalendar()[:2]


def decide(job: str, force: bool, now: datetime, payload: dict, file_out=head_ok, ipo_as_of: str = None,
           results_date: str = None, breakout_as_of: str = None) -> dict:
    """ipo_as_of: date of the published IPO list, '' if there is none yet, None to leave it out.
    results_date: the same for the list of upcoming results; breakout_as_of: the same for the weekly breakout list."""
    today = now.date()
    after = (now.hour, now.minute) >= STOCK_FILE_AFTER
    data_day = today if nse_calendar.is_trading_day(today) and after else nse_calendar.prev_session(today)
    key = data_day.strftime("%Y%m%d")
    sent = bool(payload.get("as_of") and payload["as_of"] >= data_day.isoformat() and payload.get("telegram_sent"))
    notes = []

    picks = False
    if job in ("picks", "both"):
        if sent and not force:
            notes.append(f"main post for {payload['as_of']} already sent")
        elif data_day == today and not file_out(CM_URL.format(d=key)):
            notes.append(f"NSE stock file for {data_day} not out yet")
        else:
            picks = True

    ipo = False
    if job in ("picks", "both") and ipo_as_of is not None and ipo_as_of < data_day.isoformat():
        ipo = picks or data_day != today or file_out(CM_URL.format(d=key))

    breakout = False
    if (job in ("picks", "both") and breakout_as_of is not None and breakout_as_of < data_day.isoformat()
            and week_end(data_day)):
        breakout = picks or ipo or data_day != today or file_out(CM_URL.format(d=key))

    results = (job in ("picks", "both") and results_date is not None and results_date < today.isoformat()
               and nse_calendar.is_trading_day(today) and (now.hour, now.minute) >= RESULTS_AFTER)

    calls = False
    if job in ("calls", "both"):
        day = data_day if picks else (date.fromisoformat(payload["as_of"]) if payload.get("as_of") else None)
        nxt = nse_calendar.next_session(day) if day else None
        if day is None:
            notes.append("no payload yet")
        elif not picks and not payload.get("telegram_sent"):
            notes.append(f"main post for {day} not sent yet")
        elif not picks and (payload.get("calls_sent") or payload.get("calls_status") not in ("pending", "send_failed")):
            notes.append(f"option post for {day} already handled")
        elif now >= datetime(nxt.year, nxt.month, nxt.day, 9, 0, tzinfo=IST):
            notes.append(f"too late for {day}'s option post")
        elif not file_out(FO_URL.format(d=day.strftime("%Y%m%d"))):
            notes.append(f"NSE F&O file for {day} not out yet")
        else:
            calls = True
    return {"picks": picks, "calls": calls, "ipo": ipo, "results": results, "breakout": breakout,
            "any": picks or calls or ipo or results or breakout, "data_day": data_day.isoformat(), "notes": notes}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", choices=["picks", "calls", "both"], default="both")
    ap.add_argument("--force", action="store_true", help="redo the main post even if already sent")
    a = ap.parse_args()
    d = decide(a.job, a.force, datetime.now(IST), latest_payload(), ipo_as_of=ipo_date(latest_payload("api/ipo_picks.json")),
               results_date=results_day(latest_payload("api/results_post.json")),
               breakout_as_of=ipo_date(latest_payload("api/breakout_picks.json")))
    print(json.dumps(d))
    path = os.getenv("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            for k in ("picks", "calls", "ipo", "results", "breakout", "any"):
                f.write(f"{k}={'true' if d[k] else 'false'}\n")


if __name__ == "__main__":
    main()
