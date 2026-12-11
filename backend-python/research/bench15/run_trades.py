"""Simulate every strategy x exit rule on every stock; write trades.pkl."""
import time, pandas as pd
from concurrent.futures import ProcessPoolExecutor
import core

LIVE = pd.read_pickle(core.out("live_signals.pkl"))
LIVE_BY_SEG = {s: g for s, g in LIVE.groupby("seg")}

def trade(rows, strat, ex, name, d, A, t, stop, score, sim_kw, extra=None):
    r = core.simulate(A, t, stop, **sim_kw)
    if r is None: return
    j, px, why = r; e = A["open"][t + 1]
    rows.append(dict(strategy=strat, exit=name, seg=name_seg, ex_fno=ex, t=t, entry_date=d.date.iat[t + 1],
                     exit_date=d.date.iat[j], entry=e, exit_px=px, ret=(px / e - 1) * 100 - core.COST,
                     days=j - t, why=why, score=score, risk_pct=None if stop is None else (e - stop) / e * 100,
                     **(extra or {})))

def work(path):
    global name_seg
    rows = []
    for seg, ex, raw in core.segments(path):
        name_seg = seg
        d = core.features(raw); A = core.arrays(d)
        for strat, sigs in core.trader_signals(d).items():
            for t, stop, score in sigs:
                for xname, kw in core.TRADER_EXITS[strat].items():
                    trade(rows, strat, ex, xname, d, A, t, stop, score, kw)
        g = LIVE_BY_SEG.get(seg)
        if g is not None:
            for s in g.itertuples():
                kws = core.LIVE_EXITS if s.picked else {k: v for k, v in core.LIVE_EXITS.items() if k[:2] in ("L0", "L2")}
                strat = "LIVE_BUYS" if s.picked else ("LIVE_WATCH" if s.tier == "WATCH" else "LIVE_AB_OVERFLOW")
                for xname, kw in kws.items():
                    trade(rows, strat, ex, xname, d, A, s.t, s.stop, s.score, kw, dict(tier=s.tier, setup=s.setup))
    return rows

if __name__ == "__main__":
    t0 = time.time()
    with ProcessPoolExecutor(8) as ex:
        R = [x for part in ex.map(work, core.FILES) for x in part]
    T = pd.DataFrame(R); T.to_pickle(core.out("trades.pkl"))
    print("trades", len(T), f"{time.time()-t0:.0f}s"); print(T.groupby(["strategy"]).size())
