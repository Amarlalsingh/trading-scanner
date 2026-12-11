"""Replay the live buy algorithm day by day (same detect + build_long_candidates as production)."""
import time, numpy as np, pandas as pd
from concurrent.futures import ProcessPoolExecutor
import core
from core import fs

def load(p):
    out = []
    for name, ex, seg in core.segments(p):
        d = fs.prepare(seg)
        out.append((name, ex, d, fs.detect(d, range(core.WARM, len(d)))))
    return out

if __name__ == "__main__":
    t0 = time.time()
    with ProcessPoolExecutor(8) as ex:
        L = [x for part in ex.map(load, core.FILES) for x in part]
    F = {s: d for s, _, d, _ in L}; S = {s: g for s, _, _, g in L}
    idx = {s: pd.Series(np.arange(len(d)), index=d.date) for s, d in F.items()}
    dates = sorted(set().union(*[set(d.date.iloc[core.WARM:]) for d in F.values()]))
    rows = []
    for dt in dates:
        t_of = lambda s, d, dt=dt: int(idx[s][dt]) if dt in idx[s].index else None
        cands = fs.build_long_candidates(F, t_of=t_of, signals=S)
        buys = [c for c in cands if c.tier in ("A", "B")][:10]
        for rank, c in enumerate(cands):
            rows.append(dict(seg=c.symbol, t=c.t, date=dt, stop=c.plan["stop"], score=c.score, tier=c.tier,
                             setup=c.setups[0]["name"], picked=c in buys))
    pd.DataFrame(rows).to_pickle(core.out("live_signals.pkl")); print("done", len(rows), f"{time.time()-t0:.0f}s")
