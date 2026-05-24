#!/usr/bin/env python3
"""Refresh daily futures open interest from NSE derivatives reports."""
from __future__ import annotations

import argparse
import io
import logging
import os
import re
import sys
import zipfile
from datetime import date, datetime
from typing import Iterable, List, Optional
from urllib.parse import urljoin

import httpx
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

from app.fo_oi import get_latest_oi_map
from app.supabase_client import get_supabase_client
from app.trading_universe import get_derivatives_universe

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("refresh_fo_open_interest")

NSE_HOME = "https://www.nseindia.com/"
REPORTS_URL = "https://www.nseindia.com/all-reports-derivatives"
ARCHIVE_BASE = "https://nsearchives.nseindia.com/"
REPORT_OVERRIDE_URL = os.getenv("NSE_DERIVATIVES_REPORT_URL", "").strip()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer": REPORTS_URL,
}

SYMBOL_ALIASES = ("symbol", "underlying", "underlying_symbol", "underlyingsymbol", "tradingsymbol")
EXPIRY_ALIASES = ("expiry", "expiry_date", "expdt", "expirydt")
INSTRUMENT_ALIASES = ("instrument", "instrumenttype", "instr")
OI_ALIASES = ("open_interest", "openinterest", "oi", "open_interest_contracts")
OI_CHANGE_ALIASES = ("change_in_oi", "chg_in_oi", "changeinoi", "oi_change")
CONTRACT_ALIASES = ("contracts", "no_of_contracts", "number_of_contracts", "volume", "contracts_traded")
CLOSE_ALIASES = ("close", "close_price", "closing_price")
SETTLE_ALIASES = ("settle_price", "settlement_price", "daily_settlement_price")


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")


def _first_column(columns: Iterable[str], aliases: Iterable[str]) -> Optional[str]:
    normalized = {_normalize(col): col for col in columns}
    for alias in aliases:
        if alias in normalized:
            return normalized[alias]
    return None


def create_session() -> httpx.Client:
    client = httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True)
    client.get(NSE_HOME)
    return client


def _extract_report_url(html: str, target_date: date, stem: str) -> Optional[str]:
    date_token = target_date.strftime("%d%m%Y")
    patterns = [
        rf'https://[^"\']*{stem}[^"\']*{date_token}[^"\']*\.zip',
        rf'/[^"\']*{stem}[^"\']*{date_token}[^"\']*\.zip',
        rf'{stem}[^"\']*{date_token}[^"\']*\.zip',
    ]
    for pattern in patterns:
        match = re.search(pattern, html, flags=re.IGNORECASE)
        if not match:
            continue
        raw = match.group(0)
        if raw.startswith("http"):
            return raw
        if raw.startswith("/"):
            return urljoin(NSE_HOME, raw)
        return urljoin(ARCHIVE_BASE, f"content/fo/{raw}")
    return None


def _download_report(client: httpx.Client, report_date: date) -> bytes:
    if REPORT_OVERRIDE_URL:
        resp = client.get(REPORT_OVERRIDE_URL)
        resp.raise_for_status()
        logger.info("Downloaded OI report from override URL: %s", REPORT_OVERRIDE_URL)
        return resp.content

    page = client.get(REPORTS_URL)
    page.raise_for_status()
    html = page.text

    urls = [
        _extract_report_url(html, report_date, "BhavCopy_NSE_FO"),
        _extract_report_url(html, report_date, "ncloi_"),
    ]

    # Conservative fallbacks based on archive naming.
    date_token = report_date.strftime("%d%m%Y")
    urls.extend([
        urljoin(ARCHIVE_BASE, f"content/fo/ncloi_{date_token}.zip"),
    ])

    for url in urls:
        if not url:
            continue
        try:
            resp = client.get(url)
            if resp.status_code == 200 and resp.content:
                logger.info("Downloaded OI report: %s", url)
                return resp.content
        except Exception:
            logger.debug("Failed OI download candidate: %s", url)

    raise RuntimeError(f"Could not locate NSE OI report for {report_date.isoformat()}")


def _read_zip_frames(blob: bytes) -> List[pd.DataFrame]:
    frames: List[pd.DataFrame] = []
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        for name in zf.namelist():
            if name.endswith("/"):
                continue
            if not name.lower().endswith((".csv", ".txt", ".dat")):
                continue
            raw = zf.read(name)
            for encoding in ("utf-8", "latin-1"):
                try:
                    text = raw.decode(encoding)
                    break
                except UnicodeDecodeError:
                    text = ""
            if not text.strip():
                continue
            for sep in (None, ",", "|", ";", "\t"):
                try:
                    frame = pd.read_csv(io.StringIO(text), sep=sep, engine="python")
                    if not frame.empty and len(frame.columns) > 1:
                        frames.append(frame)
                        break
                except Exception:
                    continue
    return frames


def _parse_trade_date(df: pd.DataFrame, fallback_date: date) -> date:
    for col in df.columns:
        norm = _normalize(col)
        if norm in ("date", "trading_date", "timestamp", "trade_date"):
            parsed = pd.to_datetime(df[col], errors="coerce", dayfirst=True).dropna()
            if not parsed.empty:
                return parsed.iloc[0].date()
    return fallback_date


def _extract_rows(df: pd.DataFrame, fallback_date: date, symbols: Optional[set[str]]) -> List[dict]:
    symbol_col = _first_column(df.columns, SYMBOL_ALIASES)
    expiry_col = _first_column(df.columns, EXPIRY_ALIASES)
    oi_col = _first_column(df.columns, OI_ALIASES)
    if not symbol_col or not expiry_col or not oi_col:
        return []

    instrument_col = _first_column(df.columns, INSTRUMENT_ALIASES)
    oi_change_col = _first_column(df.columns, OI_CHANGE_ALIASES)
    contracts_col = _first_column(df.columns, CONTRACT_ALIASES)
    close_col = _first_column(df.columns, CLOSE_ALIASES)
    settle_col = _first_column(df.columns, SETTLE_ALIASES)

    frame = df.copy()
    if instrument_col:
        frame = frame[frame[instrument_col].astype(str).str.upper().str.contains("FUT", na=False)]

    frame = frame.dropna(subset=[symbol_col, expiry_col, oi_col])
    if frame.empty:
        return []

    trade_date = _parse_trade_date(frame, fallback_date)
    rows: List[dict] = []
    for _, row in frame.iterrows():
        symbol = str(row[symbol_col]).strip().upper()
        if not symbol or (symbols and symbol not in symbols):
            continue
        expiry = pd.to_datetime(row[expiry_col], errors="coerce", dayfirst=True)
        if pd.isna(expiry):
            continue
        instrument = str(row[instrument_col]).strip().upper() if instrument_col else "FUT"
        open_interest = pd.to_numeric(row[oi_col], errors="coerce")
        if pd.isna(open_interest):
            continue

        oi_change = pd.to_numeric(row[oi_change_col], errors="coerce") if oi_change_col else None
        contracts = pd.to_numeric(row[contracts_col], errors="coerce") if contracts_col else None
        close = pd.to_numeric(row[close_col], errors="coerce") if close_col else None
        settle = pd.to_numeric(row[settle_col], errors="coerce") if settle_col else None

        rows.append({
            "symbol": symbol,
            "date": trade_date.isoformat(),
            "expiry": expiry.date().isoformat(),
            "instrument": instrument,
            "open_interest": int(open_interest),
            "oi_change": None if pd.isna(oi_change) else int(oi_change),
            "contracts": None if pd.isna(contracts) else int(contracts),
            "close": None if pd.isna(close) else round(float(close), 4),
            "settle_price": None if pd.isna(settle) else round(float(settle), 4),
        })
    return rows


def _aggregate_latest(symbols: Optional[Iterable[str]]) -> None:
    latest = get_latest_oi_map(symbols=symbols)
    if not latest:
        return
    sb = get_supabase_client()
    payload = [{"sector": f"_fo_oi_{symbol}", "data": data} for symbol, data in latest.items()]
    for i in range(0, len(payload), 500):
        sb.table("market_cache").upsert(payload[i:i + 500], on_conflict="sector").execute()
    logger.info("Stored latest OI aggregates for %d symbols", len(payload))


def refresh_fo_open_interest(report_date: Optional[date] = None, symbols: Optional[Iterable[str]] = None) -> int:
    report_date = report_date or date.today()
    symbol_filter = {s.upper() for s in symbols} if symbols else None

    client = create_session()
    blob = _download_report(client, report_date)
    frames = _read_zip_frames(blob)
    if not frames:
        raise RuntimeError("Downloaded OI archive but found no readable data files")

    rows: List[dict] = []
    for frame in frames:
        rows.extend(_extract_rows(frame, report_date, symbol_filter))

    deduped = {(r["symbol"], r["date"], r["expiry"], r["instrument"]): r for r in rows}
    final_rows = list(deduped.values())
    if not final_rows:
        raise RuntimeError("No futures OI rows could be extracted from the NSE report")

    sb = get_supabase_client()
    for i in range(0, len(final_rows), 500):
        sb.table("fo_open_interest").upsert(
            final_rows[i:i + 500],
            on_conflict="symbol,date,expiry,instrument",
        ).execute()

    _aggregate_latest(symbols=symbol_filter)
    logger.info("Stored %d futures OI rows for %s", len(final_rows), report_date.isoformat())
    return len(final_rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Refresh daily futures OI from NSE")
    parser.add_argument("--date", help="Trading date in YYYY-MM-DD format; defaults to today")
    parser.add_argument("--all-symbols", action="store_true", help="Do not filter to configured derivatives universe")
    args = parser.parse_args()

    report_date = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else None
    symbols = None if args.all_symbols else get_derivatives_universe()
    refresh_fo_open_interest(report_date=report_date, symbols=symbols)


if __name__ == "__main__":
    main()
