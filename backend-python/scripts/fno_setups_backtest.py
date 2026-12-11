#!/usr/bin/env python3
"""Replay the live F&O long picks (app/fno_setups.py) day by day.

For every trading day: detect setups on that bar, rank with the same
build_long_candidates() the live scan uses (including the monthly top-60
momentum list), take the tier A/B buys (top N),
enter at the next open and exit at the stop or on a close 15% below the
highest close since entry (sold at the next open). Trades still open when the
data ends are marked at the last close. Results are per trade, in R and in %
before costs; the portfolio test with costs is research/bench15.

  python scripts/fno_setups_backtest.py --csv-dir DIR [--top 10] [--out trades.csv]
"""
from __future__ import annotations

import argparse
import glob
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app import fno_setups as fs  # noqa: E402

WARMUP = 260


def simulate(d: pd.DataFrame, t: int, stop: float):
    """Return (R multiple, % return) or None if there is no next bar / it opens below the stop."""
    trail = 1 - fs.EXIT_RULE["trail_pct"] / 100
    o, l, c = (d[x].to_numpy(float) for x in ("open", "low", "close"))
    n = len(d)
    if t + 1 >= n:
        return None
    e = o[t + 1]
    if e <= stop:
        return None                    # gapped through the stop: skipped
    R = e - stop
    peak = e
    for j in range(t + 1, n):
        if l[j] <= stop:
            px = min(o[j], stop)
            return (px - e) / R, (px / e - 1) * 100
        peak = max(peak, c[j])
        if c[j] <= trail * peak and j + 1 < n:
            px = o[j + 1]
            return (px - e) / R, (px / e - 1) * 100
    return (c[-1] - e) / R, (c[-1] / e - 1) * 100


def _load(path: str):
    sym = os.path.basename(path)[:-4]
    df = pd.read_csv(path)
    df.columns = [x.strip().lower() for x in df.columns]
    d = fs.prepare(df)
    sigs = fs.detect(d, range(WARMUP, len(d)))
    return sym, d, sigs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv-dir", required=True)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--out")
    args = ap.parse_args()

    with ProcessPoolExecutor(args.workers) as ex:
        loaded = list(ex.map(_load, sorted(glob.glob(os.path.join(args.csv_dir, "*.csv")))))
    frames = {s: d for s, d, _ in loaded}
    signals = {s: sg for s, _, sg in loaded}
    index = {s: pd.Series(np.arange(len(d)), index=d.date) for s, d in frames.items()}
    dates = sorted(set().union(*[set(d.date.iloc[WARMUP:]) for d in frames.values()]))

    mom_list = fs.MomentumList(frames)          # month-end lists use only data up to each month-end
    rows = []
    for dt in dates:
        def t_of(s, d, dt=dt):
            return int(index[s][dt]) if dt in index[s].index else None
        cands = fs.build_long_candidates(frames, t_of=t_of, signals=signals, mom_list=mom_list)
        buys = [c for c in cands if c.tier in ("A", "B")][:args.top]
        for rank, c in enumerate(cands, 1):
            r = simulate(frames[c.symbol], c.t, c.plan["stop"])
            if r is None:
                continue
            rows.append({"date": dt, "symbol": c.symbol, "tier": c.tier, "picked": c in buys,
                         "setup": c.setups[0]["name"], "R": r[0], "pct": r[1], "risk_pct": c.plan["risk_pct"]})
    tr = pd.DataFrame(rows)
    if tr.empty:
        sys.exit("no trades")
    tr["year"] = pd.to_datetime(tr.date).dt.year

    def table(g):
        return g.groupby("year").agg(avgR=("R", "mean"), avg_pct=("pct", "mean"),
                                     win=("R", lambda x: (x > 0).mean()), n=("R", "size")).round(3)

    picked = tr[tr.picked]
    print(f"\nDaily buys (tier A/B, above the 200 EMA, on the top-60 momentum list, top {args.top}), entry next open, stop / 15% trail")
    print(table(picked))
    print(f"all: {picked.R.mean():+.3f}R  {picked.pct.mean():+.2f}%  win {(picked.R > 0).mean():.0%}  n {len(picked)}  "
          f"({len(picked) / len(dates):.1f} per day)")
    for tier in ("A", "B", "WATCH"):
        g = tr[tr.tier == tier]
        print(f"\nTier {tier}:")
        print(table(g))
    print("\nBy setup (buys):")
    print(picked.groupby("setup").R.agg(avgR="mean", n="size").round(3))
    if args.out:
        tr.to_csv(args.out, index=False)


if __name__ == "__main__":
    main()
