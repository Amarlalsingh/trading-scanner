"""Helpers for futures open interest data."""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional

from .supabase_client import get_supabase_client


def classify_oi_flow(price_change_pct: float | None, oi_change_pct: float | None) -> str:
    """Classify the common price/OI regime for a symbol."""
    if price_change_pct is None or oi_change_pct is None:
        return "unknown"
    if price_change_pct > 0 and oi_change_pct > 0:
        return "long_buildup"
    if price_change_pct < 0 and oi_change_pct > 0:
        return "short_buildup"
    if price_change_pct > 0 and oi_change_pct < 0:
        return "short_covering"
    if price_change_pct < 0 and oi_change_pct < 0:
        return "long_unwinding"
    return "flat"


def get_latest_oi_map(symbols: Optional[Iterable[str]] = None) -> Dict[str, Dict]:
    """Return the latest aggregated futures OI snapshot keyed by symbol."""
    sb = get_supabase_client()

    date_res = sb.table("fo_open_interest").select("date").order("date", desc=True).limit(1).execute()
    if not date_res.data:
        return {}
    latest_date = date_res.data[0]["date"]

    query = sb.table("fo_open_interest").select(
        "symbol,date,expiry,instrument,open_interest,oi_change,contracts,close,settle_price"
    ).eq("date", latest_date)
    if symbols:
        query = query.in_("symbol", list(symbols))
    rows = query.execute().data or []

    result: Dict[str, Dict] = {}
    for row in rows:
        symbol = row["symbol"]
        bucket = result.setdefault(symbol, {
            "symbol": symbol,
            "date": latest_date,
            "total_oi": 0,
            "total_oi_change": 0,
            "total_contracts": 0,
            "futures_contracts": [],
            "front_expiry": None,
            "front_oi": None,
            "close": None,
            "settle_price": None,
        })
        oi = int(row.get("open_interest") or 0)
        oi_change = int(row.get("oi_change") or 0)
        contracts = int(row.get("contracts") or 0)
        expiry = row.get("expiry")

        bucket["total_oi"] += oi
        bucket["total_oi_change"] += oi_change
        bucket["total_contracts"] += contracts
        bucket["futures_contracts"].append({
            "expiry": expiry,
            "instrument": row.get("instrument"),
            "open_interest": oi,
            "oi_change": oi_change,
            "contracts": contracts,
            "close": row.get("close"),
            "settle_price": row.get("settle_price"),
        })
        if bucket["front_expiry"] is None or (expiry and expiry < bucket["front_expiry"]):
            bucket["front_expiry"] = expiry
            bucket["front_oi"] = oi
            bucket["close"] = row.get("close")
            bucket["settle_price"] = row.get("settle_price")

    prices = {}
    if result:
        price_rows = sb.table("prices").select("symbol,close,prev_close").in_("symbol", list(result.keys())).execute().data or []
        prices = {row["symbol"]: row for row in price_rows}

    for symbol, bucket in result.items():
        prev_total = bucket["total_oi"] - bucket["total_oi_change"]
        bucket["oi_change_pct"] = round((bucket["total_oi_change"] / prev_total) * 100, 2) if prev_total > 0 else None
        price = prices.get(symbol)
        if price and price.get("prev_close"):
            price_change_pct = ((float(price["close"]) - float(price["prev_close"])) / float(price["prev_close"])) * 100
            bucket["price_change_pct"] = round(price_change_pct, 2)
        else:
            bucket["price_change_pct"] = None
        bucket["oi_flow"] = classify_oi_flow(bucket["price_change_pct"], bucket["oi_change_pct"])

    return result
