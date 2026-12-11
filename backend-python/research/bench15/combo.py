import numpy as np, pandas as pd
from concurrent.futures import ProcessPoolExecutor
import core
from portfolio import run, closes
def feat(p):
    out = []
    for seg, ex, raw in core.segments(p):
        d = core.features(raw)
        out.append(pd.DataFrame({"seg": seg, "t": np.arange(len(d)), "wrsi": pd.Series(d.w_rsi.to_numpy()).ffill().to_numpy(),
                                 "above200": (d.close > d.e200).to_numpy()}))
    return out
if __name__ == "__main__":
    with ProcessPoolExecutor(8) as ex: Fe = pd.concat([x for part in ex.map(feat, core.FILES) for x in part])
    T = pd.read_pickle(core.out("trades.pkl")); T["entry_date"] = pd.to_datetime(T.entry_date)
    L = T[T.strategy == "LIVE_BUYS"].merge(Fe, on=["seg", "t"], how="left")
    CL = closes(); jobs = []
    variants = {"all live buys": L.wrsi.notna() | True, "stock above 200 EMA": L.above200, "weekly RSI >= 60": L.wrsi >= 60,
                "above 200 EMA & wRSI >= 60": L.above200 & (L.wrsi >= 60)}
    for ex_name in ["L2 SL + 20d low, no time limit", "L7 SL + 15% off top"]:
        for vname, m in variants.items():
            g = L[m & (L.exit == ex_name)]
            print(f"{ex_name:<32} {vname:<28} trades {len(g):>6}  avg {g.ret.mean():5.2f}%  win {(g.ret>0).mean()*100:4.1f}%  %/100d {g.ret.sum()/g.days.sum()*100:5.2f}")
            for seed in range(12):
                gg = g.copy(); gg["score"] = np.random.default_rng(seed).random(len(gg)); jobs.append(((ex_name, vname, seed), gg, 10, CL))
    with ProcessPoolExecutor(8) as ex: R = list(ex.map(run, jobs))
    df = pd.DataFrame([dict(exit=k[0], filt=k[1], **m) for k, N, m, _ in R])
    pd.set_option("display.width", 250)
    print(df.groupby(["exit", "filt"], sort=False).agg(CAGR_med=("CAGR", "median"), CAGR_p10=("CAGR", lambda x: x.quantile(.1)),
          DD_med=("maxDD", "median"), worst_yr=("worst_yr", "median"), y2011=("y2011", "median"), y2018=("y2018", "median"), invested=("invested", "median")).round(1).to_string())
