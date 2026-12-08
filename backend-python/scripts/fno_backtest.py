#!/usr/bin/env python3
"""Backtest the F&O setup engine (app/fno_engine.py).

For every historical bar where a setup fires, simulate the engine's own
trade plan: enter next session only if price trades through the trigger,
exit at the stop, at +2R, or at the close after 15 sessions. Results are
in R multiples (1R = entry-to-stop distance), before costs.

It also replays the live ranking day by day and reports how the daily
top-10 longs (and top-5 shorts) would have done.

Caveats: the universe is today's F&O list (survivorship bias), costs and
slippage are ignored (~0.1R per trade on F&O futures), and an intraday bar
that touches both stop and target counts as a loss.

Usage:
  python scripts/fno_backtest.py --csv-dir /path/to/csvs      # SYMBOL.csv files
  python scripts/fno_backtest.py --eod2                       # EOD2 daily dir
"""
from __future__ import annotations

import argparse
import os
import sys
import warnings
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.fno_engine import (  # noqa: E402
    EXIT_RULES, SymbolScan, build_candidates, make_plan, rs_score_series, scan_symbol,
)

warnings.filterwarnings("ignore")


def simulate(d: pd.DataFrame, t: int, plan: dict, side: str):
    """R multiple of a trade, simulated in the frame's own price space.

    Short trades run on the mirrored frame, where they are ordinary longs.
    """
    horizon, target_r = EXIT_RULES[side]["max_days"], EXIT_RULES[side]["target_r"]
    n = len(d)
    i = t + 1
    if i >= n:
        return None
    o, h, l, c = (d[col].to_numpy(float) for col in ("open", "high", "low", "close"))
    trig, stop = plan["entry"], plan["stop"]
    if h[i] < trig:
        return None  # never triggered
    entry = max(o[i], trig)
    risk = entry - stop
    if risk <= 0:
        return None
    tgt = entry + target_r * risk
    last = min(n - 1, i + horizon - 1)
    for j in range(i, last + 1):
        if l[j] <= stop:
            px = stop if j == i else min(o[j], stop)
            return (px - entry) / risk
        if h[j] >= tgt:
            return target_r
    if last - i + 1 < horizon and last == n - 1:
        return None  # trade still open at the end of the data
    return (c[last] - entry) / risk


def _scan_file(args):
    sym, path = args
    df = pd.read_csv(path)
    df.columns = [x.strip().lower() for x in df.columns]
    scans = scan_symbol(sym, df, only_last=False)
    trades = []
    for s in scans:
        for hts in s.hits:
            for j, t in enumerate(hts.idx):
                plan = make_plan(s.d, int(t), float(hts.trigger[j]), float(hts.stop[j]), s.side)
                if plan is None:
                    continue
                r = simulate(s.d, int(t), plan, s.side)
                if r is not None:
                    trades.append((sym, s.side, hts.name, s.d["date"].iloc[t], r))
    # Keep frames light for the parent: only what ranking needs.
    keep = ["date", "open", "high", "low", "close", "ema50", "ema200", "atr", "rvol",
            "ret21", "ret63", "ret126", "mom12", "near_hi"]
    light = [SymbolScan(s.symbol, s.side, s.d[keep].copy(), s.k, s.hits) for s in scans]
    return trades, light


def summarize(trades: pd.DataFrame, by) -> pd.DataFrame:
    g = trades.groupby(by)["r"]
    out = pd.DataFrame({
        "trades": g.size(),
        "avg_R": g.mean().round(3),
        "win%": g.apply(lambda x: (x > 0).mean() * 100).round(1),
        "win>1R%": g.apply(lambda x: (x >= 1.0).mean() * 100).round(1),
        "stopped%": g.apply(lambda x: (x <= -0.99).mean() * 100).round(1),
    })
    return out.sort_values("avg_R", ascending=False)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv-dir")
    ap.add_argument("--eod2", action="store_true")
    ap.add_argument("--top-long", type=int, default=10)
    ap.add_argument("--top-short", type=int, default=5)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--out", help="write per-trade CSV here")
    args = ap.parse_args()

    from app.trading_universe import get_derivatives_universe
    universe = get_derivatives_universe()
    if args.csv_dir:
        base = args.csv_dir
    else:
        from app.ingest import EOD2_DAILY_DIR
        base = os.path.abspath(EOD2_DAILY_DIR)
    files = []
    for sym in universe:
        for name in (f"{sym}.csv", f"{sym.lower()}.csv"):
            p = os.path.join(base, name)
            if os.path.isfile(p):
                files.append((sym, p))
                break
    print(f"Scanning {len(files)} / {len(universe)} symbols from {base}")

    all_trades, scans = [], []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for trades, light in pool.map(_scan_file, files, chunksize=4):
            all_trades.extend(trades)
            scans.extend(light)
    tr = pd.DataFrame(all_trades, columns=["symbol", "side", "setup", "date", "r"])
    if tr.empty:
        print("No trades.")
        return
    tr["year"] = pd.to_datetime(tr["date"]).dt.year
    print(f"\n{len(tr)} simulated setup trades, {tr['date'].min().date()} → {tr['date'].max().date()}")
    print("\n── Every setup, every occurrence (R per trade, before costs) ──")
    print(summarize(tr, ["side", "setup"]).to_string())
    print("\n── By year ──")
    print(summarize(tr, ["side", "year"]).to_string())

    # ── Replay the daily ranking ───────────────────────────────────────────
    date_idx = {id(s): pd.Series(np.arange(len(s.d)), index=s.d["date"]) for s in scans}
    hit_dates = defaultdict(list)
    for s in scans:
        for hts in s.hits:
            for t in hts.idx:
                hit_dates[s.d["date"].iloc[t]].append(s)
    # Momentum and RS percentiles per date and side, across the whole universe.
    rank_frames = {}
    for side in ("LONG", "SHORT"):
        side_scans = [s for s in scans if s.side == side]
        rank_frames[side] = {
            "mom_pct": pd.DataFrame({s.symbol: s.d["mom12"].set_axis(s.d["date"]) for s in side_scans}
                                    ).rank(axis=1, pct=True),
            "rs_pct": pd.DataFrame({s.symbol: rs_score_series(s.d).set_axis(s.d["date"]) for s in side_scans}
                                   ).rank(axis=1, pct=True),
        }

    picks = []
    for dt in sorted(hit_dates):
        day_scans = list({id(s): s for s in hit_dates[dt]}.values())
        ranks = {}
        for s in day_scans:
            entry = {}
            for key, frame in rank_frames[s.side].items():
                v = frame.at[dt, s.symbol] if dt in frame.index else np.nan
                if np.isfinite(v):
                    entry[key] = float(v)
            ranks[(s.symbol, s.side)] = entry
        cands = build_candidates(day_scans, t_of=lambda s: int(date_idx[id(s)].get(dt, -1)), ranks=ranks)
        for side, top in (("LONG", args.top_long), ("SHORT", args.top_short)):
            for rank, cd in enumerate([c for c in cands if c.side == side][:top], 1):
                s = next(x for x in day_scans if x.symbol == cd.symbol and x.side == side)
                # Re-derive the plan in the scan's own price space for simulation.
                k = s.k
                to_own = (lambda p: k / p) if k else (lambda p: p)
                plan = {"entry": to_own(cd.plan["entry"]), "stop": to_own(cd.plan["stop"])}
                r = simulate(s.d, cd.t, plan, side)
                picks.append((dt, side, rank, cd.symbol, cd.primary, round(cd.score, 3), r))
    pk = pd.DataFrame(picks, columns=["date", "side", "rank", "symbol", "primary", "score", "r"])
    taken = pk.dropna(subset=["r"])
    print("\n── Daily ranked picks (what Telegram would have sent) ──")
    for side in ("LONG", "SHORT"):
        x = taken[taken.side == side]
        if x.empty:
            continue
        trig = len(x) / max(1, len(pk[pk.side == side])) * 100
        print(f"{side}: {len(x)} triggered trades ({trig:.0f}% of picks triggered), "
              f"avg {x.r.mean():.3f}R, win {(x.r > 0).mean() * 100:.1f}%, "
              f">=1R {(x.r >= 1).mean() * 100:.1f}%")
        by_rank = x.assign(bucket=pd.cut(x["rank"], [0, 3, 5, 10], labels=["1-3", "4-5", "6-10"]))
        print(by_rank.groupby("bucket", observed=True)["r"].agg(["size", "mean"]).round(3).to_string())
        x = x.assign(year=pd.to_datetime(x.date).dt.year)
        print(x.groupby("year")["r"].agg(["size", "mean"]).round(3).to_string())
        print(x.groupby("primary")["r"].agg(["size", "mean"]).round(3).sort_values("mean").to_string())
    if args.out:
        tr.to_csv(args.out, index=False)
        pk.to_csv(os.path.splitext(args.out)[0] + "_picks.csv", index=False)


if __name__ == "__main__":
    main()
