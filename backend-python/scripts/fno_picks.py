#!/usr/bin/env python3
"""Daily F&O picks: scan the F&O universe, rank setups, publish.

Longs come from app/fno_setups.py (bounces, reversals, breakouts with tier
filters, above the 200 EMA) plus its weekly-RSI momentum list; shorts from
app/fno_engine.py.

Outputs
  * R2 CDN:   api/fno_picks.json (latest) and api/fno_picks/<as_of>.json
  * Telegram: tier A/B buys (and top shorts) with entry / stop / exit rule and
              plain-English reasons; weekly momentum buys and exits once a week
              closes. WATCH setups are UI only. Sent once per trading date;
              reruns only refresh the JSON unless --force-telegram.

Called from daily_run.py with the already-ingested frames, or standalone:
  python scripts/fno_picks.py --source eod2            # EOD2 daily CSV dir
  python scripts/fno_picks.py --source r2              # adjusted candles on R2
  python scripts/fno_picks.py --csv-dir DIR --dry-run  # local test, no publish
"""
from __future__ import annotations

import argparse
import html
import json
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

from app import fno_setups  # noqa: E402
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
# random pick orders). Shorts: scripts/fno_backtest.py, before costs. Update when re-calibrating.
BACKTEST_NOTE = {
    "period": "2011 – 2026 (shorts: 2024 – 2026)",
    "long": "Buys as a 10-stock portfolio: about 23% a year, worst fall −30%; 37% of trades win, after costs",
    "momentum": "Weekly momentum: about 22% a year, worst fall −28%; 38% of trades win, after costs",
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

    long_cands = fno_setups.build_long_candidates(prepared)
    buys = [c for c in long_cands if c.tier in ("A", "B")]
    watch = [c for c in long_cands if c.tier == "WATCH"]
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
            "plan": {k: (_round(v) if k != "max_days" else v) for k, v in c.plan.items() if k != "risk"},
            "context": {
                "close": _round(ctx["close"]),
                "momentum_rank": round(ctx["mom_pct"] * 100) if ctx.get("mom_pct") is not None else None,
                "rs5": round(ctx["rs5"], 1) if ctx.get("rs5") is not None else None,
                "gap_pct": round(ctx["gap_pct"], 2) if ctx.get("gap_pct") is not None else None,
                "rvol": round(ctx["rvol"], 2) if ctx.get("rvol") else None,
                "atr_pct": round(ctx["atr_pct"], 2),
                "holds_lows": ctx["holds_lows"],
                "ema_ride": ctx["ema_ride"],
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
                "momentum_rank": round(ctx["mom_pct"] * 100) if ctx.get("mom_pct") is not None else None,
                "rs_rank": round(ctx["rs_pct"] * 100) if ctx.get("rs_pct") is not None else None,
                "rvol": round(ctx["rvol"], 2) if ctx.get("rvol") else None,
                "atr_pct": round(ctx["atr_pct"], 2),
                "below_52w_high_pct": round(ctx["near_high_pct"], 1) if ctx.get("near_high_pct") is not None else None,
                "trend_up": bool(ctx["trend"]) if c.side == "LONG" else None,
                "trend_down": bool(ctx["trend"]) if c.side == "SHORT" else None,
            },
        }

    followers = fno_setups.ema_followers(prepared)
    mom = fno_setups.weekly_momentum(prepared)

    def pack_mom(x):
        keep = ("symbol", "status", "rsi", "rsi_prev", "close", "entry_date", "entry", "gain_pct", "weeks", "mom12_pct")
        return {k: (round(v, 1) if k in ("rsi", "rsi_prev", "gain_pct", "mom12_pct") and v is not None else
                    _round(v) if k in ("close", "entry") else v) for k, v in x.items() if k in keep}
    regime_frames = {s: d.rename(columns={"e50": "ema50", "e200": "ema200"}) for s, d in prepared.items()}
    return {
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
        "ema_followers": [{k: (_round(v) if isinstance(v, float) and k not in ("respect",) else
                               round(v, 2) if k == "respect" else v) for k, v in f.items()} for f in followers],
        "rules": {"LONG": dict(fno_setups.EXIT_RULE), "MOMENTUM": dict(fno_setups.MOM_RULE),
                  "SHORT": dict(EXIT_RULES["SHORT"])},
        "backtest": BACKTEST_NOTE,
        "telegram_sent": False,
    }


# ── Telegram ──────────────────────────────────────────────────────────────────

def _px(p: Optional[float]) -> str:
    if p is None:
        return "–"
    return f"₹{p:,.0f}" if p >= 1000 else f"₹{p:,.2f}"


def _long_lines(p: dict) -> List[str]:
    sym = html.escape(p["symbol"])
    plan, ctx = p["plan"], p["context"]
    labels = " + ".join(html.escape(s["label"]) for s in p["setups"][:3])
    badge = "⭐ " if p.get("tier") == "A" else ""
    lines = [f"<b>{p['rank']}. {badge}{sym}</b> {_px(ctx['close'])} · {labels}"]
    for s in p["setups"][:2]:
        lines.append(f"   ▸ {html.escape(s['reason'])}")
    if p.get("notes"):
        note = "; ".join(p["notes"])
        lines.append("   ▸ " + html.escape(note[:1].upper() + note[1:], quote=False))
    lines.append(f"   <b>Buy at open</b> (ref {_px(plan['entry'])}) · SL {_px(plan['stop'])} ({plan['risk_pct']:.1f}%)"
                 f" · then trail {plan['trail_pct']:.0f}% below the highest close")
    return lines


def _item_lines(p: dict) -> List[str]:
    sym = html.escape(p["symbol"])
    plan, ctx = p["plan"], p["context"]
    labels = " + ".join(html.escape(s["label"]) for s in p["setups"][:3])
    lines = [f"<b>{p['rank']}. {sym}</b> {_px(ctx['close'])} · {labels}"]
    for s in p["setups"][:2]:
        lines.append(f"   ▸ {html.escape(s['reason'])}")
    extra = []
    if ctx.get("momentum_rank") is not None:
        word = "momentum" if p["side"] == "LONG" else "weakness"
        extra.append(f"12M {word} rank {ctx['momentum_rank']}/100")
    if p["side"] == "LONG" and ctx.get("below_52w_high_pct") is not None:
        extra.append(f"{ctx['below_52w_high_pct']:.1f}% below 52W high")
    if extra:
        lines.append("   ▸ " + " · ".join(extra))
    verb = "Buy above" if p["side"] == "LONG" else "Sell below"
    lines.append(f"   <b>{verb} {_px(plan['entry'])}</b> · SL {_px(plan['stop'])} ({plan['risk_pct']:.1f}%)"
                 f" · T1 {_px(plan['t1'])} · T2 {_px(plan['t2'])}")
    return lines


def _chunks(header: List[str], items: List[List[str]], footer: List[str], limit: int = 3900) -> List[str]:
    """Split items across messages so each stays under Telegram's 4096-char cap."""
    msgs, cur = [], list(header)
    for it in items:
        block = [""] + it
        if len("\n".join(cur + block + footer)) > limit and len(cur) > len(header):
            msgs.append("\n".join(cur))
            cur = ["<i>(continued)</i>"]
        cur += block
    msgs.append("\n".join(cur + footer))
    return msgs


def build_messages(payload: dict) -> List[str]:
    as_of = datetime.fromisoformat(payload["as_of"]).strftime("%a %d %b")
    nxt = datetime.fromisoformat(payload["for_session"]).strftime("%a %d %b")
    reg = payload.get("regime") or {}
    reg_txt = (f"F&O breadth: {reg['above50_pct']}% above 50 EMA, {reg['above200_pct']}% above 200 EMA "
               f"({reg['label']})") if reg.get("above50_pct") is not None else ""
    msgs = []
    longs, shorts = payload["longs"], payload["shorts"]
    rules = payload["rules"]
    if longs:
        header = [f"🟢 <b>F&amp;O — {len(longs)} to BUY for {nxt}</b>",
                  f"<i>From the {as_of} close · {html.escape(reg_txt)}</i>",
                  "<i>⭐ = volatile stock outperforming the market · all are above their 200 EMA</i>"]
        footer = ["",
                  f"<i>Buy at the open; skip if it opens below the SL. Then sell on a close "
                  f"{rules['LONG']['trail_pct']:.0f}% below the highest close since you bought: no target, "
                  f"no time limit. The SL sits under the setup's own low, so size positions by the risk %.</i>"]
        msgs += _chunks(header, [_long_lines(p) for p in longs], footer)
    if shorts:
        header = [f"🔴 <b>F&amp;O — top {len(shorts)} short setups for {nxt}</b>",
                  f"<i>Breakdowns in the weakest F&amp;O names</i>"]
        footer = ["",
                  f"<i>Enter only if price trades below the trigger. Exit at SL, T2 or after "
                  f"{rules['SHORT']['max_days']} sessions.</i>"]
        msgs += _chunks(header, [_item_lines(p) for p in shorts], footer)
    if not longs:
        watch = payload.get("watch") or []
        names = ", ".join(html.escape(p["symbol"]) for p in watch[:8])
        msgs.insert(0, f"⚪️ <b>F&amp;O — no qualifying buys for {nxt}</b>\n<i>{html.escape(reg_txt)}</i>"
                       + (f"\n\nOn the watchlist (pattern only, no proven edge): {names}" if names else ""))
    mom = payload.get("momentum") or {}
    if mom.get("fresh") and (mom.get("new") or mom.get("exits")):
        wk = datetime.fromisoformat(mom["week_ending"]).strftime("%a %d %b")
        lines = [f"📈 <b>Weekly momentum — week ending {wk}</b>",
                 f"<i>Weekly RSI(14) closed above 70. Buy at the next open ({nxt}); sell when a weekly close "
                 f"has RSI under 65. No fixed stop: the weekly rule is the exit.</i>"]
        if mom.get("new"):
            lines += ["", f"<b>Buy ({len(mom['new'])})</b>, strongest 12-month momentum first:"]
            for i, x in enumerate(mom["new"][:TOP_MOMENTUM_TG], 1):
                m12 = f" · 12M {x['mom12_pct']:+.0f}%" if x.get("mom12_pct") is not None else ""
                lines.append(f"{i}. <b>{html.escape(x['symbol'])}</b> {_px(x['close'])} · weekly RSI "
                             f"{x['rsi_prev']:.1f} → {x['rsi']:.1f}{m12}")
            if len(mom["new"]) > TOP_MOMENTUM_TG:
                lines.append(f"<i>+{len(mom['new']) - TOP_MOMENTUM_TG} more on the site</i>")
        if mom.get("exits"):
            ex = ", ".join(f"{html.escape(x['symbol'])}"
                           + (f" ({x['gain_pct']:+.0f}% since {datetime.fromisoformat(x['entry_date']).strftime('%d %b')})"
                              if x.get("gain_pct") is not None else "") for x in mom["exits"])
            lines += ["", f"<b>Sell at the next open</b> (weekly RSI fell under 65): {ex}"]
        lines += ["", f"<i>Still holding under the rule: {len(mom.get('holding') or [])} stocks (list on the site).</i>"]
        msgs.append("\n".join(lines))
    at_ema = [f for f in payload.get("ema_followers") or [] if f.get("at_ema_today")]
    if at_ema:
        names = ", ".join(f"{html.escape(f['symbol'])} ({f['respect'] * 100:.0f}% of {f['touches']})" for f in at_ema[:8])
        msgs[-1] += (f"\n\n📐 <b>At their 21 EMA today</b> — stocks whose past 21 EMA pullbacks held: {names}. "
                     f"<i>Trend-follow watch: exit on a close 0.5 ATR under the EMA. Few big winners, many small "
                     f"losses — not a tested buy.</i>")
    bt = payload["backtest"]
    msgs[-1] += (f"\n\n<i>Backtest {bt['period']}: {html.escape(bt['long'])}. {html.escape(bt['momentum'])}. "
                 f"{html.escape(bt['short'])}. Past results, not a promise; educational, not investment advice.</i>"
                 f"\nscanbreakout.com/derivatives")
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
        payload["telegram_sent"] = send_telegram(payload)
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
