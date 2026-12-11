import numpy as np, pandas as pd
import core
from concurrent.futures import ProcessPoolExecutor
from portfolio import run, closes
KEYS = [("LIVE_BUYS", "L0 now: SL / 4R / 42d"), ("LIVE_BUYS", "L2 SL + 20d low, no time limit"),
        ("LIVE_BUYS", "L6 L2, after +30%: 15% off top"), ("LIVE_BUYS", "L7 SL + 15% off top"),
        ("MOMENTUM_WRSI70", "T: wk RSI<65 only"), ("MOMENTUM_WRSI70", "ours: 20d low"),
        ("SUPERTREND_WEEKLY", "T: wk close<supertrend(8,4)"), ("REVERSAL_MONTHLY", "T: monthly alligator or 15% off top"),
        ("ATH52_BREAKOUT", "T: SL + monthly close<2nd prev low")]
if __name__ == "__main__":
    T = pd.read_pickle(core.out("trades.pkl")); T["entry_date"] = pd.to_datetime(T.entry_date); CL = closes()
    jobs = []
    for k in KEYS:
        g = T[(T.strategy == k[0]) & (T.exit == k[1])]
        for seed in range(16):
            gg = g.copy(); gg["score"] = np.random.default_rng(seed).random(len(gg)); jobs.append(((k, seed), gg, 10, CL))
    with ProcessPoolExecutor(8) as ex: R = list(ex.map(run, jobs))
    df = pd.DataFrame([dict(strategy=k[0][0], exit=k[0][1], **m) for k, N, m, _ in R])
    pd.set_option("display.width", 250); pd.set_option("display.max_colwidth", 40)
    q = df.groupby(["strategy", "exit"], sort=False).agg(CAGR_p10=("CAGR", lambda x: x.quantile(.1)), CAGR_med=("CAGR", "median"),
        CAGR_p90=("CAGR", lambda x: x.quantile(.9)), DD_med=("maxDD", "median"), DD_worst=("maxDD", "min"), worst_yr_med=("worst_yr", "median"))
    print("10 slots, random pick order, 16 runs each"); print(q.round(1).to_string())
