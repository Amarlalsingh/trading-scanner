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

from app import fno_options, fno_sectors, fno_setups, nse_calendar  # noqa: E402
from app.fno_engine import (  # noqa: E402
    EXIT_RULES, build_candidates, cross_sectional, market_regime, scan_symbol,
)
from app.trading_universe import get_derivatives_universe  # noqa: E402

logger = logging.getLogger("fno_picks")

TOP_LONG = 20          # swing buys per day (more than 10 happened on 4 days in 2011-26)
TOP_SHORT = 5
TOP_WATCH = 15
LATEST_KEY = "api/fno_picks.json"
POSTED_KEY = "api/fno_posted.json"      # which BUYs went out on Telegram
MAX_STALE_DAYS = 4  # don't send Telegram for data older than this
IST = timezone(timedelta(hours=5, minutes=30))
CALL_KEYS = ("calls", "calls_status", "calls_sent", "calls_sent_at")   # owned by fno_calls_post.py

# Long-term (weekly momentum) buys: all are listed in Telegram and on the site, no cap.

# Backtest summary shown with the picks. Longs and momentum: research/bench15 (2011-2026,
# 289 current + former F&O stocks, 10 equal slots, 0.4% round-trip costs, median of
# random pick orders; with the monthly top-60 momentum list). These figures run high:
# the same method put a Nifty200 Momentum 30 copy ~10 pts/yr above the real ETF in 2023-26.
# Shorts: scripts/fno_backtest.py, before costs. Update when re-calibrating.
BACKTEST_NOTE = {
    "period": "2011 – 2026 (shorts: 2024 – 2026)",
    "long": "Swing buys as a 10-stock portfolio: about 4 in 10 trades win, the account fell up to 33% from its high",
    "momentum": "Long-term picks: about 4 in 10 trades win, the account fell up to 26% from its high",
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
    return nse_calendar.next_session(d)


def _round(p: Optional[float]) -> Optional[float]:
    if p is None or not np.isfinite(p):
        return None
    return round(float(p), 2)


def compute_picks(frames: Dict[str, pd.DataFrame], posted: dict, top_long: int = TOP_LONG,
                  top_short: int = TOP_SHORT) -> dict:
    """Scan, rank and return the JSON payload (no side effects). ``posted``: the BUYs we sent (load_posted())."""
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
        positions = fno_setups.track_buys(prepared, posted["swing"])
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
    mom = fno_setups.weekly_momentum(prepared, mom_list=mom_list, posted=posted["long"])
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
    # Calls come later, in their own post, once NSE's F&O file is out (scripts/fno_calls_post.py).
    payload.update(calls=[], calls_status="pending", calls_sent=False)
    return payload


# ── Telegram ──────────────────────────────────────────────────────────────────

def pack_positions(positions: Optional[List[dict]], today_buys: set) -> Optional[dict]:
    """Posted daily buys still held, to sell, stopped today, and recently closed (see fno_setups.track_buys)."""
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
            "closed": closed[:30]}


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


def _tag(sym: str) -> str:
    """#SYMBOL so tapping it in Telegram shows every post about the stock; names a hashtag can't hold stay plain."""
    return "#" + sym if re.fullmatch(r"[A-Za-z0-9_]+", sym) else html.escape(sym)


def _mark(pct: Optional[float]) -> str:
    return "❌" if (pct or 0) < 0 else "✅"


def _pc(pct: Optional[float], dp: int = 1) -> str:
    if pct is None:
        return ""
    if round(pct, dp) == 0:
        return f"{0:.{dp}f}%"
    return f"{pct:+.{dp}f}%".replace("-", "−")


def _exp(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d %b").lstrip("0")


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
    """Telegram is the product. One action message a day (sell, buy, option), always in that order, naming the
    day to act on. Fridays add two short messages: the week's exits and every open pick. Rules live in the pin."""
    as_of = date.fromisoformat(payload["as_of"])
    act = datetime.fromisoformat(payload["for_session"])
    day = act.strftime("%a %d %b").upper()
    dname = act.strftime("%A")
    longs = payload["longs"]
    pos = payload.get("positions") or {}
    mom = payload.get("momentum") or {}
    alerts = payload.get("call_alerts") or {}
    weekly = bool(mom.get("fresh"))
    w_new = (mom.get("new") or []) if weekly else []
    w_exit = (mom.get("exits") or []) if weekly else []
    stopped, trailed = pos.get("stopped") or [], pos.get("sell") or []
    call_sold = {e["symbol"]: e for e in alerts.get("with_stock") or []}
    expiring = alerts.get("expiring") or []
    swing_open = {p["symbol"]: p for p in pos.get("open") or []}
    long_open = {x["symbol"]: x for x in mom.get("holding") or []}
    n_sell = len(stopped) + len(trailed) + len(w_exit) + len(call_sold) + len(expiring)
    n_buy = len(longs) + len(w_new)
    still_open = (set(swing_open) | set(long_open) | {e["symbol"] for e in payload.get("open_calls") or []})

    if payload.get("late"):
        head = [f"📅 <b>{day}</b> · ⚠️ sent late, after the 9:15 am open",
                f"Prices are from {as_of.strftime('%a %d %b')}'s close. Check the live price before you act."]
    else:
        head = [f"📅 <b>{day}</b> · act at the 9:15 am open"]
    if not n_sell and not n_buy:
        head.append(f"✅ Nothing to do on {dname}." + (" Hold all our open picks." if still_open else ""))
        blocks = [head]
    else:
        head.append(" · ".join(x for x in (f"{n_sell} to sell" if n_sell else "", f"{n_buy} to buy" if n_buy else "") if x))
        blocks = [head]
    if n_sell:
        b = ["⛔ <b>SELL</b>"]
        for p in stopped:
            b.append(f"{_mark(p['gain_pct'])} <b>{_tag(p['symbol'])}</b> {_pc(p['gain_pct'])} · stop-loss hit. If your GTT didn't sell it, sell at the open.")
        for p in trailed:
            b.append(f"{_mark(p['gain_pct'])} <b>{_tag(p['symbol'])}</b> {_pc(p['gain_pct'])} · fell 15% from its peak. Sell.")
        for p in stopped + trailed:
            e = call_sold.get(p["symbol"])
            if e:
                b.append(f"   Bought the call? Also sell {html.escape(e['contract'])}.")
        for x in w_exit:
            b.append(f"{_mark(x.get('gain_pct'))} <b>{_tag(x['symbol'])}</b> {_pc(x.get('gain_pct'))} · weekly uptrend ended. Sell.")
        for e in expiring:
            b.append(f"⏳ <b>{_tag(e['symbol'])} {e['strike']:g} CE</b> ({_exp(e['expiry'])}) · expiry is near, sell this call."
                     f" Own {html.escape(e['symbol'])} shares? Keep them.")
        blocks.append(b)
    if longs:
        b = [f"🛒 <b>BUY · SWING</b> (with stop-loss) · top = strongest"]
        for p in longs:
            plan = p["plan"]
            b.append(f"<b>{_tag(p['symbol'])}</b> ~{_rs(plan.get('entry'))} · SL {_rs(plan.get('stop'))}")
        if any(not p.get("repeat") for p in longs):
            b.append("🎯 Trade options? A call on these may follow in a second post later this evening.")
        blocks.append(b)
    if w_new:
        b = ["🛒 <b>BUY · LONG-TERM</b> (no stop-loss, held for weeks or months)"]
        for x in w_new:
            b.append(f"<b>{_tag(x['symbol'])}</b> ~{_rs(x.get('close'))}")
        blocks.append(b)
    if (n_sell or n_buy) and still_open:
        blocks.append(["✋ All our other open picks: hold." + (" Full list below." if weekly else "")])
    msgs = _pack(blocks)
    msgs[-1] += "\n\n<i>Rules: pinned message · not investment advice</i>"
    if not weekly:
        return msgs

    # Friday: the week's exits, then every open pick (alphabetical, to check what you still hold)
    start = as_of - timedelta(days=as_of.weekday())          # Monday of this week
    week = [(p["symbol"], p.get("ret_pct"), "swing", "") for p in pos.get("closed") or []
            if p.get("exit_date") and start <= date.fromisoformat(p["exit_date"][:10]) <= as_of]
    week += [(p["symbol"], p["gain_pct"], "swing", f"sold at {dname}'s open") for p in trailed]
    week += [(p["symbol"], p["gain_pct"], "swing", "") for p in stopped]
    week += [(x["symbol"], x.get("gain_pct"), "long-term", f"sold at {dname}'s open") for x in w_exit if x.get("gain_pct") is not None]
    if week:
        won = sum((r or 0) > 0 for _, r, _, _ in week)
        avg = sum(r or 0 for _, r, _, _ in week) / len(week)
        lines = [f"📊 <b>WEEK OF {start.strftime('%d').lstrip('0')}–{as_of.strftime('%d %b').lstrip('0').upper()}</b> · "
                 f"{len(week)} closed · {won} won · {len(week) - won} lost · avg {_pc(avg)}"]
        lines += [f"{'✅' if (r or 0) > 0 else '❌'} {html.escape(sym)} {_pc(r)} ({kind}{', ' + note if note else ''})"
                  for sym, r, kind, note in week]
        msgs.append("\n".join(lines))
    sold = {p["symbol"] for p in stopped + trailed}
    sw = sorted((p for s_, p in swing_open.items() if s_ not in sold), key=lambda p: p["symbol"])
    lt = sorted((x for s_, x in long_open.items() if s_ not in {x["symbol"] for x in w_exit}), key=lambda x: x["symbol"])
    oc = sorted(payload.get("open_calls") or [], key=lambda e: e["symbol"])
    if sw or lt or oc:
        lines = ["📋 <b>OPEN PICKS</b> · hold the ones you own (% = gain since our entry)"]
        if sw:
            lines += ["", f"Swing ({len(sw)}): " + ", ".join(f"{html.escape(p['symbol'])} {_pc(p['gain_pct'], 0)}" for p in sw)]
        if lt:
            lines += ["", f"Long-term ({len(lt)}): " + ", ".join(
                f"{html.escape(x['symbol'])} {_pc(x.get('gain_pct'), 0)}".strip() for x in lt)]
        if oc:
            lines += ["", "Calls: " + ", ".join(f"{html.escape(e['contract'])} (sell by {_day(e['sell_by'])})" for e in oc)]
        lines += ["", "You only hold the picks you bought. That's fine."]
        msgs.append("\n".join(lines))
    return msgs


def build_option_message(payload: dict, calls: List[dict]) -> str:
    """The evening's second post: a call option on each fresh swing buy, once NSE's F&O prices are out."""
    act = datetime.fromisoformat(payload["for_session"])
    lines = [f"🎯 <b>OPTION · {act.strftime('%a %d %b').upper()}</b> · high risk · act at the 9:15 am open",
             "A call on today's swing buy" + ("s" if len(calls) > 1 else "") + ", for those who trade options."]
    for c in calls:
        sl = f"SL ₹{c['sl_premium']:g} · " if c.get("sl_premium") else ""
        lines += ["", f"BUY <b>{_tag(c['symbol'])} {c['strike']:g} CE</b> · {_exp(c['expiry'])} expiry · ~₹{c['premium']:g}",
                  f"{sl}sell by {_day(c['sell_by'])} at the latest",
                  f"1 lot ≈ ₹{c['lot_cost']:,} (you can lose all of it)"]
    lines += ["", "<i>Rules: pinned message · not investment advice</i>"]
    return "\n".join(lines)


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


def load_posted() -> dict:
    """Every BUY sent on Telegram: {"since": as_of, "swing": {symbol: [as_of, ...]}, "long": {symbol: [week_ending, ...]}}.
    Only these are treated as held. It starts empty at the first post (24 Dec 2026); the buys posted
    before that are deliberately not in it. A failed read raises: carrying on without the record would drop people's SELL posts."""
    from app.r2_storage import ACCESS_KEY, BUCKET, get_r2_client
    if ACCESS_KEY:
        try:
            return json.loads(get_r2_client().get_object(Bucket=BUCKET, Key=POSTED_KEY)["Body"].read())
        except Exception as e:
            if (getattr(e, "response", None) or {}).get("Error", {}).get("Code") not in ("NoSuchKey", "404"):
                raise
    return {"swing": {}, "long": {}}


def add_posted(posted: dict, payload: dict) -> dict:
    """Record the BUYs of a post that went out."""
    mom = payload.get("momentum") or {}
    posted.setdefault("since", payload["as_of"])
    new = [("swing", p["symbol"], payload["as_of"]) for p in payload["longs"]]
    new += [("long", x["symbol"], mom["week_ending"]) for x in mom.get("new") or [] if mom.get("fresh")]
    for kind, sym, day in new:
        days = posted[kind].setdefault(sym, [])
        if day not in days:
            days.append(day)
    return posted


def _now_ist() -> datetime:
    return datetime.now(IST)


def publish(payload: dict, telegram: bool = True, force_telegram: bool = False) -> dict:
    """Upload JSON to R2 and send Telegram once per trading date."""
    from app.r2_storage import ACCESS_KEY, upload_cache_version
    r2_ok = bool(ACCESS_KEY)
    prev = _r2_get_json(LATEST_KEY) if r2_ok else None
    already = bool(prev and prev.get("as_of") == payload["as_of"] and prev.get("telegram_sent"))
    age = (date.today() - date.fromisoformat(payload["as_of"])).days

    if prev and prev.get("as_of") == payload["as_of"] and not force_telegram:
        payload.update({k: prev[k] for k in CALL_KEYS if k in prev})   # keep the option post's state on reruns
        if "calls_status" not in prev:
            # Published before the separate option post existed: it never gets one on a rerun.
            payload.update(calls=[], calls_status="legacy", calls_sent=False)
    if not telegram:
        payload["telegram_sent"] = already
    elif already and not force_telegram:
        logger.info("Telegram: F&O picks for %s already sent — skipping", payload["as_of"])
        payload["telegram_sent"] = True
    elif age > MAX_STALE_DAYS and not force_telegram:
        logger.warning("Telegram: data is %d days old (%s) — not sending", age, payload["as_of"])
    else:
        payload["late"] = _now_ist() >= datetime.combine(date.fromisoformat(payload["for_session"]),
                                                        datetime.min.time(), IST).replace(hour=9, minute=15)
        log = (_r2_get_json(fno_options.LOG_KEY) or {}).get("calls", []) if r2_ok else []
        log, payload["call_alerts"] = fno_options.close_calls(log, payload)
        payload["open_calls"] = [e for e in log if e.get("status") == "OPEN"]
        payload["telegram_sent"] = send_telegram(payload)
        if r2_ok and payload["telegram_sent"]:
            _r2_put_json(POSTED_KEY, add_posted(load_posted(), payload))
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
    payload = compute_picks(fno, load_posted())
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

    payload = compute_picks(frames, load_posted())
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
