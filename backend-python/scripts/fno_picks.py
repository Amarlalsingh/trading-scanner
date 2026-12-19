#!/usr/bin/env python3
"""Daily F&O picks: scan the F&O universe, rank setups, publish.

Longs come from app/fno_setups.py (bounces, reversals, breakouts with tier
filters, above the 200 EMA) plus its weekly-RSI momentum list; shorts from
app/fno_engine.py.

Outputs
  * R2 CDN:   api/fno_picks.json (latest) and api/fno_picks/<as_of>.json
  * Telegram: one short message - tier A/B buys and top shorts with today's
              move, a one-line reason and the stop distance; weekly momentum
              buys and sells once the week closes. Prices, plans and the rest
              are on the site. Sent once per trading date; reruns only refresh
              the JSON unless --force-telegram.

Called from daily_run.py with the already-ingested frames, or standalone:
  python scripts/fno_picks.py --source eod2            # EOD2 daily CSV dir
  python scripts/fno_picks.py --source r2              # adjusted candles on R2
  python scripts/fno_picks.py --csv-dir DIR --dry-run  # local test, no publish
"""
from __future__ import annotations

import argparse
import html
import json
import re
import logging
import os
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"))
except ImportError:  # optional for local runs
    pass

from app import fno_options, fno_sectors, fno_setups  # noqa: E402
from app.fno_engine import (  # noqa: E402
    EXIT_RULES, build_candidates, cross_sectional, market_regime, scan_symbol,
)
from app.trading_universe import get_derivatives_universe  # noqa: E402

logger = logging.getLogger("fno_picks")

TOP_LONG = 10
TOP_SHORT = 5
TOP_WATCH = 15
LATEST_KEY = "api/fno_picks.json"
MAX_STALE_DAYS = 4  # don't send Telegram for data older than this

TOP_MOMENTUM_TG = 10      # weekly momentum buys listed in Telegram (all on the site)

# Backtest summary shown with the picks. Longs and momentum: research/bench15 (2011-2026,
# 289 current + former F&O stocks, 10 equal slots, 0.4% round-trip costs, median of
# random pick orders; with the monthly top-60 momentum list). These figures run high:
# the same method put a Nifty200 Momentum 30 copy ~10 pts/yr above the real ETF in 2023-26.
# Shorts: scripts/fno_backtest.py, before costs. Update when re-calibrating.
BACKTEST_NOTE = {
    "period": "2011 – 2026 (shorts: 2024 – 2026)",
    "long": "Buys as a 10-stock portfolio: about 30% a year, worst fall −33%; 40% of trades win, after costs",
    "momentum": "Weekly momentum: about 25% a year, worst fall −26%; 39% of trades win, after costs",
    "short": "Top-5 shorts: +0.13R per trade, 45% winners, before costs",
}


# ── Data loading ──────────────────────────────────────────────────────────────

def load_eod2(symbols: List[str]) -> Dict[str, pd.DataFrame]:
    from app.ingest import EOD2_DAILY_DIR, _adjust_splits, _read_eod2_csv
    base = os.path.abspath(EOD2_DAILY_DIR)
    frames = {}
    for sym in symbols:
        for name in (f"{sym.lower()}.csv", f"{sym}.csv"):
            path = os.path.join(base, name)
            if os.path.isfile(path):
                df = _read_eod2_csv(path)
                if not df.empty:
                    df = df.sort_values("date").reset_index(drop=True)
                    frames[sym] = _adjust_splits(df, sym)
                break
    return frames


def load_r2(symbols: List[str]) -> Dict[str, pd.DataFrame]:
    from app.r2_storage import download_csv
    frames = {}
    for sym in symbols:
        path = download_csv(sym)
        if not path:
            continue
        try:
            df = pd.read_csv(path)
            df.columns = [c.strip().lower() for c in df.columns]
            frames[sym] = df
        finally:
            os.unlink(path)
    return frames


def load_csv_dir(base: str, symbols: List[str]) -> Dict[str, pd.DataFrame]:
    frames = {}
    for sym in symbols:
        for name in (f"{sym}.csv", f"{sym.lower()}.csv"):
            path = os.path.join(base, name)
            if os.path.isfile(path):
                df = pd.read_csv(path)
                df.columns = [c.strip().lower() for c in df.columns]
                frames[sym] = df
                break
    return frames


# ── Compute ───────────────────────────────────────────────────────────────────

def _next_session(d: date) -> date:
    nxt = d + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt


def _round(p: Optional[float]) -> Optional[float]:
    if p is None or not np.isfinite(p):
        return None
    return round(float(p), 2)


def compute_picks(frames: Dict[str, pd.DataFrame], top_long: int = TOP_LONG,
                  top_short: int = TOP_SHORT) -> dict:
    """Scan, rank and return the JSON payload (no side effects)."""
    last_dates = {}
    for sym, df in frames.items():
        if df is None or len(df) == 0:
            continue
        last_dates[sym] = pd.to_datetime(df["date"]).max().date()
    if not last_dates:
        raise RuntimeError("no price data for the F&O universe")
    # The trading date most symbols have; anything older is stale/suspended.
    as_of = pd.Series(list(last_dates.values())).mode().max()
    current = {s: frames[s] for s, dt in last_dates.items() if dt == as_of}
    stale = sorted(s for s, dt in last_dates.items() if dt != as_of)
    if stale:
        logger.info("Skipping %d symbols not updated to %s: %s", len(stale), as_of, ", ".join(stale[:15]))

    prepared, scans = {}, []
    for sym, df in current.items():
        try:
            d = fno_setups.prepare(df)
            if len(d) >= fno_setups.MIN_BARS:
                prepared[sym] = d
            scans.extend(scan_symbol(sym, df, only_last=True, sides=("SHORT",)))
        except Exception:
            logger.exception("F&O scan failed: %s", sym)

    day_chg = {}
    for sym, d in prepared.items():
        c = d["close"].to_numpy(float)
        if len(c) >= 2 and c[-2] > 0:
            day_chg[sym] = round((c[-1] / c[-2] - 1) * 100, 2)

    mom_list = fno_setups.MomentumList(prepared)
    long_cands = fno_setups.build_long_candidates(prepared, mom_list=mom_list)
    buys = [c for c in long_cands if c.tier in ("A", "B")]
    watch = [c for c in long_cands if c.tier == "WATCH"]
    try:
        positions = fno_setups.track_buys(prepared, mom_list, top_n=top_long)
    except Exception:
        logger.exception("position tracking failed")
        positions = None
    repeats = fno_setups.repeats_of(positions or [], [c.symbol for c in buys[:top_long]])
    today_buys = {c.symbol for c in buys[:top_long]}
    ranks = cross_sectional(scans, lambda s: len(s.d) - 1)
    cands = build_candidates(scans, ranks=ranks)
    shorts = [c for c in cands if c.side == "SHORT"][:top_short]

    def pack_long(c, rank):
        ctx = c.context
        return {
            "rank": rank,
            "symbol": c.symbol,
            "side": "LONG",
            "tier": c.tier,
            "score": round(c.score, 3),
            "primary": c.setups[0]["name"],
            "primary_label": c.setups[0]["label"],
            "setups": c.setups,
            "notes": fno_setups.context_lines(ctx, c.tier),
            "repeat": ({k: (_round(v) if k in ("entry", "stop") else round(v, 1) if k == "gain_pct" else v)
                        for k, v in repeats[c.symbol].items()} if c.symbol in repeats else None),
            "plan": {k: (_round(v) if k != "max_days" else v) for k, v in c.plan.items() if k != "risk"},
            "context": {
                "close": _round(ctx["close"]),
                "day_chg_pct": day_chg.get(c.symbol),
                "momentum_rank": round(ctx["mom_pct"] * 100) if ctx.get("mom_pct") is not None else None,
                "rs5": round(ctx["rs5"], 1) if ctx.get("rs5") is not None else None,
                "gap_pct": round(ctx["gap_pct"], 2) if ctx.get("gap_pct") is not None else None,
                "rvol": round(ctx["rvol"], 2) if ctx.get("rvol") else None,
                "atr_pct": round(ctx["atr_pct"], 2),
                "holds_lows": ctx["holds_lows"],
                "ema_ride": ctx["ema_ride"],
                "list_rank": ctx.get("list_rank"),
                "in_list": ctx.get("in_list"),
                **sec_ctx(c.symbol),
            },
        }

    def pack(c, rank):
        ctx = c.context
        return {
            "rank": rank,
            "symbol": c.symbol,
            "side": c.side,
            "score": round(c.score, 3),
            "primary": c.primary,
            "primary_label": c.setups[0]["label"],
            "setups": c.setups,
            "plan": {k: (_round(v) if k not in ("max_days",) else v) for k, v in c.plan.items()},
            "context": {
                "close": _round(ctx["close"]),
                "day_chg_pct": day_chg.get(c.symbol),
                "momentum_rank": round(ctx["mom_pct"] * 100) if ctx.get("mom_pct") is not None else None,
                "rs_rank": round(ctx["rs_pct"] * 100) if ctx.get("rs_pct") is not None else None,
                "rvol": round(ctx["rvol"], 2) if ctx.get("rvol") else None,
                "atr_pct": round(ctx["atr_pct"], 2),
                "below_52w_high_pct": round(ctx["near_high_pct"], 1) if ctx.get("near_high_pct") is not None else None,
                "trend_up": bool(ctx["trend"]) if c.side == "LONG" else None,
                "trend_down": bool(ctx["trend"]) if c.side == "SHORT" else None,
                **sec_ctx(c.symbol),
            },
        }

    followers = fno_setups.ema_followers(prepared)
    mom = fno_setups.weekly_momentum(prepared, mom_list=mom_list)
    turns = fno_setups.turnaround_watch(prepared, mom_list=mom_list)
    try:
        sectors = fno_sectors.sector_strength(prepared)
    except Exception:
        logger.exception("sector strength failed")
        sectors = {"as_of": None, "rows": [], "sector_of": {}}
    sec_of = sectors.get("sector_of", {})
    sec_rank = {r["sector"]: r["rank"] for r in sectors.get("rows", [])}

    def sec_ctx(sym):
        g = sec_of.get(sym)
        return {"sector": g, "sector_rank": sec_rank.get(g)}

    def pack_mom(x):
        keep = ("symbol", "status", "rsi", "rsi_prev", "close", "entry_date", "entry", "gain_pct", "weeks", "mom12_pct",
                "week_chg_pct", "below_high_pct", "list_rank")
        return {k: (round(v, 1) if k in ("rsi", "rsi_prev", "gain_pct", "mom12_pct", "week_chg_pct", "below_high_pct", "list_rank")
                    and v is not None else
                    _round(v) if k in ("close", "entry") else v) for k, v in x.items() if k in keep} | sec_ctx(x["symbol"])
    regime_frames = {s: d.rename(columns={"e50": "ema50", "e200": "ema200"}) for s, d in prepared.items()}
    payload = {
        "as_of": as_of.isoformat(),
        "for_session": _next_session(as_of).isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "universe": len(frames),
        "scanned": len(prepared),
        "stale_symbols": stale,
        "regime": market_regime(regime_frames),
        "candidates": {"long": len(buys), "watch": len(watch),
                       "short": sum(c.side == "SHORT" for c in cands)},
        "longs": [pack_long(c, i) for i, c in enumerate(buys[:top_long], 1)],
        "watch": [pack_long(c, i) for i, c in enumerate(watch[:TOP_WATCH], 1)],
        "shorts": [pack(c, i) for i, c in enumerate(shorts, 1)],
        "momentum": {"week_ending": mom["week_ending"], "fresh": mom["fresh"],
                     "new": [pack_mom(x) for x in mom["new"]], "exits": [pack_mom(x) for x in mom["exits"]],
                     "holding": [pack_mom(x) for x in mom["holding"]]},
        "momentum_list": mom_list.current(),
        "positions": pack_positions(positions, today_buys),
        "sectors": {"as_of": sectors.get("as_of"), "of": sectors.get("of"),
                    "fno_avg": {k: round(v, 1) for k, v in (sectors.get("fno_avg") or {}).items()},
                    "rows": [{k: (round(v, 1) if isinstance(v, float) else v) for k, v in r.items()}
                             for r in sectors.get("rows", [])]},
        "turnaround": [{k: (round(v, 1) if k.endswith("_pct") else _round(v) if isinstance(v, float) else v)
                        for k, v in x.items()} for x in turns],
        "ema_followers": [{k: (_round(v) if isinstance(v, float) and k not in ("respect",) else
                               round(v, 2) if k == "respect" else v) for k, v in f.items()} for f in followers],
        "rules": {"LONG": dict(fno_setups.EXIT_RULE), "MOMENTUM": dict(fno_setups.MOM_RULE),
                  "SHORT": dict(EXIT_RULES["SHORT"])},
        "backtest": BACKTEST_NOTE,
        "telegram_sent": False,
    }
    try:
        payload["calls"] = fno_options.calls_for(payload["longs"], as_of)
    except Exception:
        logger.exception("call option lookup failed")
        payload["calls"] = []
    return payload


# ── Telegram ──────────────────────────────────────────────────────────────────

def pack_positions(positions: Optional[List[dict]], today_buys: set) -> Optional[dict]:
    """Daily buys still held, to sell, stopped today, and recently closed (see fno_setups.track_buys)."""
    if positions is None:
        return None

    def pk(p):
        q = {k: (_round(v) if k in ("entry", "stop", "high_close", "trail_level", "exit_px") else
                 round(v, 1) if k in ("gain_pct", "ret_pct") else v) for k, v in p.items()}
        if p["symbol"] in today_buys:
            q["buy_today"] = True
        return q
    by = lambda st: [pk(p) for p in positions if p["status"] == st]
    closed = sorted(by("CLOSED"), key=lambda p: p["exit_date"], reverse=True)
    return {"sell": by("SELL"), "stopped": by("STOPPED"),
            "open": sorted(by("OPEN"), key=lambda p: -p["gain_pct"]),
            "closed": closed[:30], "lookback": fno_setups.POSITION_LOOKBACK}


def _day(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d %b").lstrip("0")


def _pct(v: Optional[float]) -> str:
    return "" if v is None else f"{v:+.1f}%"


def _rs(x: Optional[float]) -> str:
    """Rupee price as a trader writes it: ₹2,719 / ₹94.0 / ₹7.45."""
    if x is None:
        return "—"
    return f"₹{x:,.0f}" if x >= 100 else f"₹{x:.1f}" if x >= 20 else f"₹{x:.2f}"


def _sym(s: str) -> str:
    return f"<b>{html.escape(s)}</b>"


SLOT = 50_000   # ₹ per pick on ₹10 lakh capital (5%), used to show results in rupees


def _tag(sym: str) -> str:
    """#SYMBOL so Telegram shows every post about the stock when tapped (tags allow letters, digits, _)."""
    return "#" + re.sub(r"[^A-Za-z0-9_]", "_", sym)


def _res(pct: Optional[float]) -> str:
    """🟢 +7.0% (+₹3,500)  /  🔴 −6.1% (−₹3,050) — result on a ₹50,000 position."""
    if pct is None:
        return ""
    rs = pct / 100 * SLOT
    return f"{'🟢' if pct >= 0 else '🔴'} {pct:+.1f}% ({'+' if rs >= 0 else '−'}₹{abs(rs):,.0f})".replace("-", "−")


def _buy_line(p: dict) -> str:
    plan = p["plan"]
    line = f"<b>{_tag(p['symbol'])}</b> at ~{_rs(plan.get('entry'))} · SL {_rs(plan.get('stop'))}"
    rep = p.get("repeat")
    if rep:
        line += f" · already a pick since {_day(rep['first_date'])}, skip if you have it"
    return line


def _lakh(x: float) -> str:
    return f"₹{x / 1e5:.0f} lakh" if x < 1e7 else f"₹{x / 1e7:.1f} crore"


def _call_card(c: dict) -> List[str]:
    return [f"BUY <b>{_tag(c['symbol'])} {c['strike']:g} CE</b> {c['expiry'][8:10]} {datetime.fromisoformat(c['expiry']).strftime('%b').upper()} at ~₹{c['premium']:g}",
            f"1 lot = ₹{c['premium']:g} × {c['lot']:,} = ₹{c['lot_cost']:,} · only if your capital is {_lakh(c['min_capital'])}+",
            f"No SL of its own: sell it when we post SELL for the stock, or by {_day(c['sell_by'])} at the latest."]


def _pack(blocks: List[List[str]], limit: int = 3900) -> List[str]:
    """Join sections into as few messages as fit under Telegram's 4096-char cap."""
    msgs, cur = [], []
    for b in blocks:
        if cur and len("\n".join(cur + [""] + b)) > limit:
            msgs.append("\n".join(cur))
            cur = []
        cur += ([""] if cur else []) + b
    if cur:
        msgs.append("\n".join(cur))
    return msgs


def build_messages(payload: dict) -> List[str]:
    """Telegram is the product. Short cards in a fixed shape (action, #stock, price, SL), results in rupees,
    nothing that needs the site. Order: sell, buy, call, weekly picks + hold list + scorecard on Fridays."""
    as_of = date.fromisoformat(payload["as_of"])
    nxt = datetime.fromisoformat(payload["for_session"]).strftime("%a %d %b").upper()
    longs = payload["longs"]
    pos = payload.get("positions") or {}
    mom = payload.get("momentum") or {}
    alerts = payload.get("call_alerts") or {}
    calls = payload.get("calls") or []
    weekly = bool(mom.get("fresh") and (mom.get("new") or mom.get("exits")))
    sells = (pos.get("sell") or []) + (pos.get("stopped") or [])
    call_sold = {e["symbol"]: e for e in alerts.get("with_stock") or []}
    expiring = alerts.get("expiring") or []
    head = [f"📅 <b>F&amp;O PICKS · FOR {nxt}</b>"]
    if not (sells or longs or weekly or expiring):
        head.append("✅ Nothing to do today. Keep holding what you have.")
    else:
        head.append("Place these tonight as AMO orders. They go through at tomorrow's open.")
    blocks = [head]
    if sells or expiring:
        b = ["⛔ <b>SELL</b>"]
        for p in pos.get("stopped") or []:
            b.append(f"<b>{_tag(p['symbol'])}</b> {_res(p['gain_pct'])} · SL hit (already out if your GTT triggered)")
        for p in pos.get("sell") or []:
            b.append(f"<b>{_tag(p['symbol'])}</b> {_res(p['gain_pct'])} · fell 15% from its top")
        for p in sells:
            e = call_sold.get(p["symbol"])
            if e:
                b.append(f"↳ also SELL <b>{html.escape(e['contract'])}</b> if you bought it")
        for e in expiring:
            b.append(f"<b>{html.escape(e['contract'])}</b> · expiry is close, sell the call (keep the shares)")
        blocks.append(b)
    if longs:
        blocks.append(["🟢 <b>BUY</b> · 5% of your capital in each (₹50,000 per ₹10 lakh)"]
                      + [_buy_line(p) for p in longs]
                      + ["Hold at most 10 daily picks. If you have 10, skip; else buy from the top.",
                         "👉 Tomorrow morning: place a GTT stop-loss at each SL."])
    if calls:
        b = ["📞 <b>CALL OPTION</b> · optional, instead of the shares"]
        for c in calls:
            b += _call_card(c)
        blocks.append(b)
    if weekly:
        b = ["📈 <b>WEEKLY PICKS</b> · separate money, 5% of capital each, max 10"]
        for x in mom.get("new") or []:
            b.append(f"BUY <b>{_tag(x['symbol'])}</b> at ~{_rs(x.get('close'))} · no SL")
        for x in mom.get("exits") or []:
            b.append(f"SELL <b>{_tag(x['symbol'])}</b> {_res(x.get('gain_pct'))} · momentum faded")
        blocks.append(b)
        gone = {p["symbol"] for p in longs} | {p["symbol"] for p in sells}
        held = [p for p in pos.get("open") or [] if p["symbol"] not in gone]
        hold = ["✋ <b>CARRYING</b> · if you own these, keep them"]
        if held:
            hold.append(f"Daily ({len(held)}): " + ", ".join(f"{html.escape(p['symbol'])} {p['gain_pct']:+.0f}%" for p in held))
        if mom.get("holding"):
            hold.append(f"Weekly ({len(mom['holding'])}): " + ", ".join(
                f"{html.escape(x['symbol'])} {x['gain_pct']:+.0f}%" if x.get("gain_pct") is not None else html.escape(x["symbol"])
                for x in mom["holding"]))
        if len(hold) > 1:
            blocks.append(hold)
        start = (as_of - timedelta(days=6)).isoformat()
        week = [(p["symbol"], p.get("ret_pct", p.get("gain_pct"))) for p in pos.get("closed") or []
                if start < p.get("exit_date", "") <= payload["for_session"]]
        week += [(p["symbol"], p["gain_pct"]) for p in sells]
        week += [(x["symbol"] + " (weekly)", x.get("gain_pct")) for x in mom.get("exits") or [] if x.get("gain_pct") is not None]
        if week:
            won = sum(r > 0 for _, r in week)
            net = sum(r for _, r in week) / 100 * SLOT
            blocks.append([f"📊 <b>THIS WEEK'S EXITS</b> · {len(week)} trades · {won} 🟢 {len(week) - won} 🔴 · "
                           f"net {'+' if net >= 0 else '−'}₹{abs(net):,.0f} on ₹50,000 each",
                           ", ".join(f"{html.escape(sym)} {r:+.1f}%".replace("-", "−") for sym, r in week)])
    elif sells or longs or expiring:
        blocks.append(["✋ Everything else you own: keep it. We post SELL when it is time."])
    msgs = _pack(blocks)
    msgs[-1] += "\n\n<i>How it works: see the pinned message · not investment advice</i>"
    return msgs


def send_telegram(payload: dict) -> bool:
    from app.telegram import _send
    ok = True
    for msg in build_messages(payload):
        ok = _send(msg, parse_mode="HTML") and ok
    return ok


# ── Publish ───────────────────────────────────────────────────────────────────

def _r2_get_json(key: str) -> Optional[dict]:
    try:
        from app.r2_storage import BUCKET, get_r2_client
        obj = get_r2_client().get_object(Bucket=BUCKET, Key=key)
        return json.loads(obj["Body"].read())
    except Exception:
        return None


def _r2_put_json(key: str, data: dict) -> None:
    from app.r2_storage import BUCKET, get_r2_client
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(data, f, default=str)
        path = f.name
    try:
        get_r2_client().upload_file(path, BUCKET, key, ExtraArgs={
            "ContentType": "application/json", "CacheControl": "public, max-age=300"})
    finally:
        os.unlink(path)


def publish(payload: dict, telegram: bool = True, force_telegram: bool = False) -> dict:
    """Upload JSON to R2 and send Telegram once per trading date."""
    from app.r2_storage import ACCESS_KEY, upload_cache_version
    r2_ok = bool(ACCESS_KEY)
    prev = _r2_get_json(LATEST_KEY) if r2_ok else None
    already = bool(prev and prev.get("as_of") == payload["as_of"] and prev.get("telegram_sent"))
    age = (date.today() - date.fromisoformat(payload["as_of"])).days

    if not telegram:
        payload["telegram_sent"] = already
    elif already and not force_telegram:
        logger.info("Telegram: F&O picks for %s already sent — skipping", payload["as_of"])
        payload["telegram_sent"] = True
    elif age > MAX_STALE_DAYS and not force_telegram:
        logger.warning("Telegram: data is %d days old (%s) — not sending", age, payload["as_of"])
    else:
        log = (_r2_get_json(fno_options.LOG_KEY) or {}).get("calls", []) if r2_ok else []
        log, payload["call_alerts"] = fno_options.update_log(log, payload)
        payload["telegram_sent"] = send_telegram(payload)
        if r2_ok and payload["telegram_sent"]:
            _r2_put_json(fno_options.LOG_KEY, {"updated": payload["as_of"], "calls": log})
        logger.info("Telegram: F&O picks sent=%s (%d buy, %d short)",
                    payload["telegram_sent"], len(payload["longs"]), len(payload["shorts"]))

    if r2_ok:
        _r2_put_json(LATEST_KEY, payload)
        _r2_put_json(f"api/fno_picks/{payload['as_of']}.json", payload)
        upload_cache_version()
        logger.info("CDN: %s uploaded (as of %s)", LATEST_KEY, payload["as_of"])
    else:
        logger.warning("R2 not configured — F&O picks not uploaded")
    return payload


def run_from_frames(frames: Dict[str, pd.DataFrame], telegram: bool = True,
                    force_telegram: bool = False) -> Optional[dict]:
    """Entry point for daily_run.py: frames may include non-F&O symbols."""
    universe = set(get_derivatives_universe())
    fno = {s: df for s, df in frames.items() if s in universe}
    if not fno:
        logger.warning("F&O picks: no F&O symbols in this run")
        return None
    payload = compute_picks(fno)
    return publish(payload, telegram=telegram, force_telegram=force_telegram)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["eod2", "r2"], default="eod2")
    ap.add_argument("--csv-dir", help="read SYMBOL.csv files from this directory instead")
    ap.add_argument("--dry-run", action="store_true", help="print the messages; no upload or send")
    ap.add_argument("--no-telegram", action="store_true")
    ap.add_argument("--force-telegram", action="store_true", help="send even if already sent today")
    ap.add_argument("--out", help="also write the JSON payload here")
    args = ap.parse_args()

    symbols = get_derivatives_universe()
    if args.csv_dir:
        frames = load_csv_dir(args.csv_dir, symbols)
    elif args.source == "r2":
        frames = load_r2(symbols)
    else:
        frames = load_eod2(symbols)
    logger.info("Loaded %d / %d F&O symbols", len(frames), len(symbols))
    if not frames:
        sys.exit("No data loaded")

    payload = compute_picks(frames)
    if args.dry_run:
        for m in build_messages(payload):
            print(m, "\n" + "-" * 60)
    else:
        payload = publish(payload, telegram=not args.no_telegram, force_telegram=args.force_telegram)
    if args.out:
        with open(args.out, "w") as f:
            json.dump(payload, f, indent=2, default=str)
    logger.info("As of %s: %d buys / %d watch / %d short candidates, buys: %s",
                payload["as_of"], payload["candidates"]["long"], payload["candidates"]["watch"],
                payload["candidates"]["short"], ", ".join(p["symbol"] for p in payload["longs"]))
    m = payload["momentum"]
    logger.info("Weekly momentum (week ending %s, fresh=%s): %d new, %d exits, %d holding",
                m["week_ending"], m["fresh"], len(m["new"]), len(m["exits"]), len(m["holding"]))


if __name__ == "__main__":
    main()
