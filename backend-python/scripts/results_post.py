#!/usr/bin/env python3
"""Upcoming quarterly results, so a position can be closed, protected or opened before the numbers are out.

Covers every F&O stock and every watchlist stock. Runs once per trading day, in the evening, in fno-picks.yml.

  * Site:     saves the dates to Supabase (result_calendar) and R2 (api/results.json, read by /results)
  * Telegram: two kinds of post, OFF unless the environment has RESULTS_TELEGRAM=1:
      - weekly summary, on the week's last trading evening: everything due up to the end of next week
      - reminder, two trading days before each result: the next session is the last full one before the result day
        (for a Saturday, Sunday or Monday result that is Friday, so the reminder goes out on Thursday evening).
        A date announced too late for that is still sent, marked as late.
    Nothing is sent when there is nothing to say.
  * State:    api/results_post.json: last date handled and which reminders went out, so nothing is sent twice.

"usually moves" is the median size of the stock's move on its last 8 results: last close before the result day to the
first close after it. That covers results that come out after market hours, and says nothing about direction.

  python scripts/results_post.py              # from GitHub Actions
  python scripts/results_post.py --dry-run    # print only; needs no keys
"""
from __future__ import annotations

import argparse
import html
import io
import json
import logging
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Optional

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from app import nse_calendar, result_calendar as rc  # noqa: E402
import fno_picks as fp  # noqa: E402

logger = logging.getLogger("results_post")

LIST_KEY = "api/results.json"
STATE_KEY = "api/results_post.json"
PAST_KEY = "api/result_dates.json"          # {"updated": iso, "dates": {symbol: [iso, ...]}}
PAST_API = "https://www.nseindia.in/api/corporate-board-meetings"
PAST_DAYS = 2 * 365 + 60                   # enough for 8 quarterly results
MIN_PAST = 4                                # fewer past results than this: no "usually moves"
CDN = (os.getenv("R2_PUBLIC_URL") or "").strip() or "https://trading-scanner.amarlalsingh1503.workers.dev"


# ── Usual move on results ─────────────────────────────────────────────────────

def past_dates(rows: Iterable[dict]) -> Dict[str, List[str]]:
    out: Dict[str, set] = {}
    for r in rows:
        d = rc._day(r.get("bm_date") or "")
        if d and r.get("bm_symbol") and "financial result" in f"{r.get('bm_purpose') or ''} {r.get('bm_desc') or ''}".lower():
            out.setdefault(r["bm_symbol"].upper(), set()).add(d.isoformat())
    return {s: sorted(v) for s, v in out.items()}


def fetch_past(start: date, end: date) -> Dict[str, List[str]]:
    import httpx
    rows: List[dict] = []
    with httpx.Client(headers={**rc.UA, "Referer": rc.NSE_PAGE}, follow_redirects=True, timeout=60) as c:
        while start <= end:
            stop = min(start + timedelta(days=89), end)
            r = c.get(PAST_API, params={"index": "equities", "from_date": f"{start:%d-%m-%Y}", "to_date": f"{stop:%d-%m-%Y}"})
            r.raise_for_status()
            rows += r.json()
            start = stop + timedelta(days=1)
    return past_dates(rows)


def load_past(symbols: Iterable[str], today: date, r2: bool) -> Dict[str, List[str]]:
    """Past result dates, topped up from NSE when the stored copy is over a week old. Never fatal: it only feeds a hint."""
    want = set(symbols)
    old = (fp._r2_get_json(PAST_KEY) or {}) if r2 else {}
    dates = {s: set(v) for s, v in (old.get("dates") or {}).items()}
    since = date.fromisoformat(old["updated"]) if old.get("updated") else None
    if since and (today - since).days < 7 and want <= set(old.get("symbols") or []):
        return {s: sorted(v) for s, v in dates.items()}
    full = since is None or not want <= set(old.get("symbols") or [])
    try:
        new = fetch_past(today - timedelta(days=PAST_DAYS) if full else since - timedelta(days=7), today)
    except Exception as e:
        logger.warning("Past result dates not refreshed: %s", e)
        return {s: sorted(v) for s, v in dates.items()}
    for s, v in new.items():
        if s in want:
            dates.setdefault(s, set()).update(v)
    out = {s: sorted(v) for s, v in dates.items()}
    if r2:
        fp._r2_put_json(PAST_KEY, {"updated": today.isoformat(), "symbols": sorted(want), "dates": out})
    return out


def usual_move(candles: pd.DataFrame, dates: List[str], today: date) -> Optional[float]:
    """Median |% move| over the last 8 results. Meetings within 15 days of each other are one result (the last one)."""
    ds = sorted(date.fromisoformat(d) for d in dates if d < today.isoformat())
    ds = [d for i, d in enumerate(ds) if i + 1 == len(ds) or (ds[i + 1] - d).days > 15][-8:]
    c = candles.sort_values("date")
    day, close = pd.to_datetime(c["date"]).dt.date.to_numpy(), c["close"].to_numpy(float)
    moves = []
    for d in ds:
        b, a = (day < d).sum() - 1, (day <= d).sum()
        if b >= 0 and a < len(day) and (day[a] - day[b]).days <= 10:
            moves.append(abs(close[a] / close[b] - 1) * 100)
    return round(float(pd.Series(moves).median()), 1) if len(moves) >= MIN_PAST else None


def usual_moves(symbols: List[str], past: Dict[str, List[str]], today: date) -> Dict[str, float]:
    import httpx

    def one(s):
        try:
            r = httpx.get(f"{CDN.rstrip('/')}/candles/{s.lower()}.csv", headers=rc.UA, timeout=20)
            r.raise_for_status()
            return s, usual_move(pd.read_csv(io.StringIO(r.text)), past.get(s, []), today)
        except Exception as e:
            logger.info("%s: no usual move (%s)", s, e)
            return s, None
    with ThreadPoolExecutor(8) as ex:
        return {s: m for s, m in ex.map(one, [s for s in symbols if past.get(s)]) if m is not None}


# ── Message ───────────────────────────────────────────────────────────────────

def open_picks(fno: Optional[dict], ipo: Optional[dict]) -> set:
    """Stocks we told people to buy and have not told them to sell."""
    fno, ipo = fno or {}, ipo or {}
    mom = fno.get("momentum") or {}
    held = {p["symbol"] for p in (fno.get("positions") or {}).get("open") or []}
    held |= {p["symbol"] for p in fno.get("longs") or []}
    held |= {p["symbol"] for k in ("holding", "new") for p in mom.get(k) or []}
    held |= {p["symbol"] for p in fno.get("open_calls") or []}
    posted = set((ipo.get("telegram") or {}).get("posted") or {})
    return held | {p["symbol"] for p in ipo.get("open") or [] if p["symbol"] in posted}


def _key(r: dict) -> str:
    return f"{r['symbol']} {r['meeting_date']}"


def _between(rows: List[dict], after: date, upto: date) -> List[dict]:
    return [r for r in rows if after.isoformat() < r["meeting_date"] <= upto.isoformat()]


def reminders(rows: List[dict], today: date, warned: Iterable[str] = ()) -> List[dict]:
    """Results not warned about yet that come after today and no later than the session after next."""
    act = nse_calendar.next_session(today)
    warned = set(warned)
    return [r for r in _between(rows, today, nse_calendar.next_session(act)) if _key(r) not in warned]


def next_week(rows: List[dict], today: date) -> List[dict]:
    """On the week's last session: everything due up to the end of next week. Any other day: nothing."""
    if not nse_calendar.is_week_last_session(today):
        return []
    return _between(rows, today, today + timedelta(days=13 - today.weekday()))


def _d(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def _by_day(rows: List[dict], fno: set, held: set, moves: Dict[str, float]) -> List[List[str]]:
    def line(r):
        s = r["symbol"]
        bits = [f"• <b>{fp._tag(s)}</b>"]
        if s in moves:
            bits.append(f"usually moves {moves[s]:.1f}%")
        if s in held:
            bits.append("⚠️ open pick")
        if s not in fno:
            bits.append("no options")
        return " · ".join(bits)

    blocks = []
    for iso in sorted({r["meeting_date"] for r in rows}):
        day = sorted((r for r in rows if r["meeting_date"] == iso),
                     key=lambda r: (r["symbol"] not in held, r["symbol"] not in fno, r["symbol"]))
        blocks.append([f"<b>{_d(date.fromisoformat(iso)).upper()}</b>"] + [line(r) for r in day])
    return blocks


def _notes(rows: List[dict], held: set, moves: Dict[str, float], *extra: str) -> List[str]:
    n = []
    if any(r["symbol"] in moves for r in rows):
        n.append("\"Usually moves\" = the middle value of its last 8 results, up or down.")
    if any(r["symbol"] in held for r in rows):
        n.append("⚠️ = one of our picks that is still open.")
    return ["<i>" + html.escape(" ".join(n + list(extra)), quote=False) + "</i>"]


def _count(rows: List[dict]) -> str:
    return f"{len(rows)} {'company' if len(rows) == 1 else 'companies'}"


def weekly_messages(rows: List[dict], today: date, fno: Iterable[str], held: Iterable[str], moves: Dict[str, float]) -> List[str]:
    due = next_week(rows, today)
    if not due:
        return []
    fno, held = set(fno), set(held)
    head = [f"🗓 <b>RESULTS IN THE COMING WEEK</b> · {_count(due)}",
            "We'll send a reminder 2 trading days before each result, so you have a full day to act."]
    return fp._pack([head] + _by_day(due, fno, held, moves)
                    + [_notes(due, held, moves, "Companies can change the date, and more may be added.",
                              "All dates: scanbreakout.com/results")])


def reminder_messages(rows: List[dict], today: date, fno: Iterable[str], held: Iterable[str], moves: Dict[str, float],
                      warned: Iterable[str] = ()) -> List[str]:
    due = reminders(rows, today, warned)
    if not due:
        return []
    fno, held, act = set(fno), set(held), nse_calendar.next_session(today)
    late = [r for r in due if r["meeting_date"] <= act.isoformat()]
    ok = [r for r in due if r not in late]
    blocks = []
    if ok:
        blocks.append([f"🔔 <b>RESULTS COMING · ACT ON {_d(act).upper()}</b> · {_count(ok)}",
                       f"{_d(act)} is the last full trading day before these results. To buy, sell or protect a position "
                       "first, do it before 3:30 pm that day. The price can jump either way once results are out."])
        blocks += _by_day(ok, fno, held, moves)
    if late:
        blocks.append(["⏰ <b>LATE NOTICE</b> · date announced or changed too late for our usual reminder"
                       + ("" if ok else ". The price can jump either way once results are out.")])
        blocks += _by_day(late, fno, held, moves)
    return fp._pack(blocks + [_notes(due, held, moves, "Companies can change the date.")])


# ── Publish ───────────────────────────────────────────────────────────────────

def telegram_on() -> bool:
    return os.getenv("RESULTS_TELEGRAM", "").strip() == "1"


def post(state: dict, msgs: List[str], keys: Iterable[str], today: date, send, enabled: bool) -> dict:
    """Send at most once a day and remember the reminders sent (keys). After a failed send the day stays open, and
    parts already sent are not repeated."""
    if state.get("date") == today.isoformat() and not state.get("failed"):
        return state
    warned = [k for k in state.get("warned") or [] if k.rsplit(" ", 1)[1] >= today.isoformat()]
    if not enabled:
        logger.info("Results posts are off (RESULTS_TELEGRAM is not 1)")
        return {"date": today.isoformat(), "warned": warned}
    done = state.get("parts_sent", 0) if state.get("date") == today.isoformat() else 0
    for i, m in enumerate(msgs):
        if i < done:
            continue
        if not send(m):
            logger.error("Results post: Telegram send failed; a later run will try again")
            return {"date": today.isoformat(), "warned": warned, "failed": True, "parts_sent": i}
    logger.info("Results post for %s: %s", today, f"{len(msgs)} message(s) sent" if msgs else "nothing due")
    return {"date": today.isoformat(), "warned": sorted(set(warned) | set(keys))}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print the post; no upload, no send")
    ap.add_argument("--today", type=date.fromisoformat, help="pretend it is this date (dry run only)")
    a = ap.parse_args()
    if a.today and not a.dry_run:
        ap.error("--today only works with --dry-run")

    r2 = bool(os.getenv("R2_ACCESS_KEY_ID")) and not a.dry_run
    today = a.today or datetime.now(fp.IST).date()
    sb = None
    if os.getenv("SUPABASE_URL") and not a.dry_run:
        from app.supabase_client import get_supabase_client
        sb = get_supabase_client()
    fno, extra = rc.symbols_to_watch(sb)
    rows, _ = rc.fetch(fno + extra, today)

    if sb is not None:
        try:
            rc.save(sb, rows, today)
        except Exception:
            logger.exception("Could not save the dates to Supabase; the site file and the post still go out")
    if r2:
        past = [r for r in fp._r2_get_json(LIST_KEY) or [] if r["meeting_date"] < today.isoformat()]
        fp._r2_put_json(LIST_KEY, past + rows)
        from app.r2_storage import upload_cache_version
        upload_cache_version()

    state = (fp._r2_get_json(STATE_KEY) or {}) if r2 else {}
    warned = state.get("warned") or []
    due = reminders(rows, today, warned)
    soon = sorted({r["symbol"] for r in due + next_week(rows, today)})
    moves = usual_moves(soon, load_past(fno + extra, today, r2), today) if soon else {}
    held = open_picks(fp._r2_get_json(fp.LATEST_KEY), fp._r2_get_json("api/ipo_picks.json")) if r2 else set()
    msgs = weekly_messages(rows, today, fno, held, moves) + reminder_messages(rows, today, fno, held, moves, warned)
    if a.dry_run:
        print("\n\n----\n\n".join(msgs) or f"(nothing to send on {today}; {len(rows)} dates known)")
        return
    from app.telegram import _send
    state = post(state, msgs, [_key(r) for r in due], today, lambda m: _send(m, parse_mode="HTML"), telegram_on())
    if r2:
        fp._r2_put_json(STATE_KEY, state)


if __name__ == "__main__":
    main()
