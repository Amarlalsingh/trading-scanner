"""Upcoming quarterly-result dates for the F&O stocks and the watchlist stocks.

Two sources are merged, because neither has every company:
  * NSE's event calendar  - one request, NSE symbols. Misses companies that report only to BSE (MCX).
  * BSE's result calendar - one request, matched on BSE's short name, which is the NSE symbol for nearly all companies.
If one source fails the other is used; if both fail fetch() raises, so an old list is never replaced by an empty one.

When the two give different dates for a company the earlier one is kept: a warning a day early is better than one a day late.
"""
from __future__ import annotations

import logging
import tempfile
from datetime import date, datetime
from typing import Callable, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger("result_calendar")

NSE_PAGE = "https://www.nseindia.in/companies-listing/corporate-filings-event-calendar"
NSE_API = "https://www.nseindia.in/api/event-calendar"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9"}


def _day(s: str) -> Optional[date]:
    for fmt in ("%d-%b-%Y", "%d %b %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(s).strip(), fmt).date()
        except ValueError:
            pass
    return None


def parse_nse(rows: Iterable[dict]) -> List[dict]:
    """Keep board meetings that will approve results. The purpose alone is not enough: some say only 'Other business matters'."""
    out = []
    for r in rows:
        d = _day(r.get("date") or "")
        text = f"{r.get('purpose') or ''} {r.get('bm_desc') or ''}".lower()
        if d and r.get("symbol") and "financial result" in text:
            out.append({"symbol": r["symbol"].strip().upper(), "company": (r.get("company") or "").strip(), "date": d})
    return out


def parse_bse(rows: Iterable[dict]) -> List[dict]:
    out = []
    for r in rows:
        d = _day(r.get("meeting_date") or "")
        if d and r.get("short_name"):
            out.append({"symbol": r["short_name"].strip().upper(), "company": (r.get("Long_Name") or "").strip(), "date": d})
    return out


def fetch_nse() -> List[dict]:
    import httpx
    with httpx.Client(headers={**UA, "Referer": NSE_PAGE}, follow_redirects=True, timeout=30) as c:
        r = c.get(NSE_API)
        if r.status_code != 200:            # the API sometimes wants the cookies its page sets
            c.get(NSE_PAGE)
            r = c.get(NSE_API)
        r.raise_for_status()
        return parse_nse(r.json())


def fetch_bse() -> List[dict]:
    from bse import BSE
    with BSE(tempfile.gettempdir()) as b:
        return parse_bse(b.resultCalendar())


def merge(lists: Iterable[List[dict]], symbols: Iterable[str], today: date) -> List[dict]:
    """One row per company: its next result date from today on."""
    want = {s.upper() for s in symbols}
    best: Dict[str, dict] = {}
    for rows in lists:
        for r in rows:
            if r["symbol"] not in want or r["date"] < today:
                continue
            old = best.get(r["symbol"])
            if old is None or r["date"] < old["date"]:
                best[r["symbol"]] = {**r, "company": r["company"] or (old or {}).get("company", "")}
    return [{"symbol": r["symbol"], "company": r["company"], "meeting_date": r["date"].isoformat()}
            for r in sorted(best.values(), key=lambda r: (r["date"], r["symbol"]))]


def fetch(symbols: Iterable[str], today: date,
          sources: Optional[Dict[str, Callable[[], List[dict]]]] = None) -> Tuple[List[dict], Dict[str, int]]:
    """(rows, {source: how many it listed}). An empty answer counts as a failure: there are always companies waiting to report."""
    got, count = [], {}
    for name, fn in (sources or {"NSE": fetch_nse, "BSE": fetch_bse}).items():
        try:
            rows = fn()
        except Exception as e:
            logger.warning("%s result calendar failed: %s", name, e)
            rows = []
        count[name] = len(rows)
        if rows:
            got.append(rows)
    if not got:
        raise RuntimeError("no result calendar available from NSE or BSE")
    rows = merge(got, symbols, today)
    logger.info("Result calendar: %s listed; %d of our stocks", count, len(rows))
    return rows, count


def symbols_to_watch(sb=None) -> Tuple[List[str], List[str]]:
    """(F&O list, watchlist stocks that are not in F&O)."""
    from app.trading_universe import get_derivatives_universe
    fno = get_derivatives_universe()
    extra: List[str] = []
    if sb is not None:
        rows = sb.table("watchlist").select("symbol").execute().data or []
        extra = sorted({r["symbol"].upper() for r in rows} - set(fno))
    return fno, extra


def save(sb, rows: List[dict], today: date) -> None:
    """Store the dates and drop an upcoming date the company has since changed. Past dates stay as history."""
    if not rows:
        return
    new = {r["symbol"]: r["meeting_date"] for r in rows}
    old = sb.table("result_calendar").select("symbol, meeting_date").gte("meeting_date", today.isoformat()).execute().data or []
    sb.table("result_calendar").upsert(rows).execute()
    for r in old:
        if r["symbol"] in new and str(r["meeting_date"])[:10] != new[r["symbol"]]:
            sb.table("result_calendar").delete().eq("symbol", r["symbol"]).eq("meeting_date", r["meeting_date"]).execute()
            logger.info("%s moved its results from %s to %s", r["symbol"], r["meeting_date"], new[r["symbol"]])
