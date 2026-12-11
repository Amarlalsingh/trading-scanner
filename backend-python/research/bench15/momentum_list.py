"""Monthly momentum list (Nifty200 Momentum 30 score) as a filter, and how often to refresh it.

Run live_signals.py --no-list and run_trades.py first (trades.pkl without the filter).

Part A: our buys / weekly momentum, only in stocks on the top-60 list; list refreshed daily, weekly,
        every 2 weeks, monthly (list in force = last refresh at or before the signal-day close).
Part B: plain 'hold the top 30, equal weight', rebalanced weekly / 2-weekly / monthly / quarterly /
        half-yearly, 0.4% round-trip cost on turnover. Optional buffer: keep a holding until it drops
        out of the top 45 (cuts churn).
Scores = Nifty200 Momentum 30 method: mean z-score of 6m and 12m return / 1y volatility.
"""
import os, sys
import numpy as np, pandas as pd
from concurrent.futures import ProcessPoolExecutor

import core  # noqa: E402
from portfolio import run  # noqa: E402


def closes():
    C = {}
    for p in core.FILES:
        for seg, ex, raw in core.segments(p):
            C[seg] = pd.Series(raw.close.to_numpy(float), index=pd.to_datetime(raw.date))
    return pd.DataFrame(C).sort_index()


def score_matrix(CL):
    lr = np.log(CL).diff()
    vol = lr.rolling(251, min_periods=200).std() * np.sqrt(252)
    ok = CL.rolling(250).count() >= 200
    m6 = (CL / CL.shift(126) - 1) / vol
    m12 = (CL / CL.shift(252) - 1) / vol
    m6, m12 = m6.where(ok), m12.where(ok)
    both = m6.notna() & m12.notna()
    m6, m12 = m6.where(both), m12.where(both)
    z = lambda m: m.sub(m.mean(1), axis=0).div(m.std(1), axis=0)
    return (z(m6) + z(m12)) / 2


def schedule(idx, freq):
    s = pd.Series(idx, index=idx)
    if freq == "daily":
        return list(idx)
    if freq == "weekly":
        return s.groupby(idx.to_period("W")).last().tolist()
    if freq == "2-weekly":
        return s.groupby(idx.to_period("W")).last().tolist()[::2]
    if freq == "monthly":
        return s.groupby(idx.to_period("M")).last().tolist()
    if freq == "quarterly":
        return [d for d in s.groupby(idx.to_period("M")).last() if d.month in (3, 6, 9, 12)]
    if freq == "half-yearly":
        return [d for d in s.groupby(idx.to_period("M")).last() if d.month in (6, 12)]
    raise ValueError(freq)


def member(trades, rank, dates, n):
    """rank: DataFrame of ranks (1 = best) per day. Uses the last refresh date <= signal day."""
    eff = pd.DatetimeIndex(dates)
    sig = pd.to_datetime(trades.entry_date) - pd.Timedelta(days=1)
    pos = eff.searchsorted(sig, side="right") - 1
    R = rank.loc[eff]
    cols = {c: i for i, c in enumerate(R.columns)}
    arr = R.to_numpy()
    out = np.zeros(len(trades), bool)
    for i, (p, s) in enumerate(zip(pos, trades.seg.to_numpy())):
        if p >= 0 and s in cols:
            v = arr[p, cols[s]]
            out[i] = np.isfinite(v) and v <= n
    return out


def hold_top(CL, rank, dates, n=30, buffer=None, cost=0.004):
    rets = CL.pct_change(fill_method=None).fillna(0)
    reb = set(dates)
    w, nav, out, turns = None, 1.0, [], []
    for d in CL.index[CL.index >= "2010-12-01"]:
        if w is not None:
            r = rets.loc[d, w.index]
            nav *= 1 + float((w * r).sum())
            w = w * (1 + r); w = w / w.sum()
        if d in reb:
            rk = rank.loc[d].dropna()
            if len(rk) < n:
                continue
            if buffer and w is not None:
                keep = [s for s in w.index if rk.get(s, np.inf) <= buffer]
                add = [s for s in rk.sort_values().index if s not in keep][: max(n - len(keep), 0)]
                names = (keep + add)[:max(n, len(keep))]
            else:
                names = list(rk.sort_values().index[:n])
            nw = pd.Series(1 / len(names), index=names)
            u = nw.index.union(w.index) if w is not None else nw.index
            t = (nw.reindex(u).fillna(0) - (w.reindex(u).fillna(0) if w is not None else 0)).abs().sum() / 2
            nav *= 1 - t * cost; turns.append(t); w = nw
        if d >= pd.Timestamp("2011-01-01"):
            out.append((d, nav))
    nav = pd.Series(dict(out)); nav = nav / nav.iloc[0]
    yrs = (nav.index[-1] - nav.index[0]).days / 365.25
    yr = nav.resample("YE").last().pct_change(); yr.iloc[0] = nav.resample("YE").last().iloc[0] - 1
    return dict(CAGR=(nav.iloc[-1] ** (1 / yrs) - 1) * 100, maxDD=(nav / nav.cummax() - 1).min() * 100,
                worst_yr=yr.min() * 100, turnover_yr=sum(turns) / yrs * 100,
                y2018=yr[yr.index.year == 2018].iloc[0] * 100, y2020=yr[yr.index.year == 2020].iloc[0] * 100,
                y2022=yr[yr.index.year == 2022].iloc[0] * 100)


if __name__ == "__main__":
    CL = closes()
    Z = score_matrix(CL)
    rank = Z.rank(axis=1, ascending=False)
    pd.set_option("display.width", 220)

    print("Part B: hold the top 30, equal weight, 0.4% round-trip cost")
    rows = []
    for f in ["weekly", "2-weekly", "monthly", "quarterly", "half-yearly"]:
        for buf in (None, 45):
            m = hold_top(CL, rank, schedule(CL.index, f), 30, buf)
            rows.append(dict(rebalance=f, buffer="keep while in top 45" if buf else "strict top 30", **m))
    print(pd.DataFrame(rows).round(1).to_string(index=False))

    T = pd.read_pickle(core.out("trades.pkl")); T["entry_date"] = pd.to_datetime(T.entry_date)
    T = T[T.entry_date >= "2011-01-01"]
    base = {"Our buys": T[(T.strategy == "LIVE_BUYS") & (T.exit == "L7 SL + 15% off top")],
            "Weekly momentum": T[(T.strategy == "MOMENTUM_WRSI70") & (T.exit == "T: wk RSI<65 only")]}
    variants = {}
    for name, g in base.items():
        variants[(name, "no filter")] = g
        for f in ["daily", "weekly", "2-weekly", "monthly"]:
            variants[(name, f"top 60, {f}")] = g[member(g, rank, schedule(CL.index, f), 60)]
    print("\nPart A: per trade")
    for k, g in variants.items():
        print(f"{k[0]:<16} {k[1]:<20} trades/yr {len(g)/16:>5.0f}  avg {g.ret.mean():5.2f}%  win {(g.ret > 0).mean()*100:4.1f}%")
    jobs = []
    for k, g in variants.items():
        for seed in range(12):
            gg = g.copy(); gg["score"] = np.random.default_rng(seed).random(len(gg))
            jobs.append(((k, seed), gg, 10, CL))
    with ProcessPoolExecutor(8) as ex:
        R = list(ex.map(run, jobs))
    df = pd.DataFrame([dict(system=k[0][0], filt=k[0][1], **m) for k, N, m, _ in R])
    print("\nPart A: 10 slots, random pick order, 12 runs each (medians)")
    print(df.groupby(["system", "filt"], sort=False).agg(
        CAGR=("CAGR", "median"), p10=("CAGR", lambda x: x.quantile(.1)), p90=("CAGR", lambda x: x.quantile(.9)),
        maxDD=("maxDD", "median"), worst_yr=("worst_yr", "median"), invested=("invested", "median"),
        y2018=("y2018", "median"), y2020=("y2020", "median")).round(1).to_string())
