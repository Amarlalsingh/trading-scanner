import pandas as pd, numpy as np
import core
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30); pd.set_option("display.max_rows", 80); pd.set_option("display.max_colwidth", 44)
T = pd.read_pickle(core.out("trades.pkl")); T["yr"] = pd.to_datetime(T.entry_date).dt.year
T = T[T.yr >= 2011]
def stats(g):
    s = g.groupby("seg").ret.sum().sort_values(ascending=False)
    by = g.groupby("yr").ret.mean()
    return pd.Series({"trades": len(g), "per_yr": len(g) / g.yr.nunique(), "win%": (g.ret > 0).mean() * 100,
        "avg%": g.ret.mean(), "med%": g.ret.median(), "avg_win%": g.ret[g.ret > 0].mean(), "avg_loss%": g.ret[g.ret <= 0].mean(),
        "days": g.days.mean(), "%/100d": g.ret.sum() / g.days.sum() * 100, "yrs+": f"{(by > 0).sum()}/{len(by)}",
        "11-16": g[g.yr <= 2016].ret.mean(), "17-21": g[(g.yr > 2016) & (g.yr <= 2021)].ret.mean(), "22-26": g[g.yr > 2021].ret.mean(),
        "no_top10": g[~g.seg.isin(s.index[:10])].ret.mean(), "former_fno": g[g.ex_fno].ret.mean(), "open%": (g.why == "open").mean() * 100})
out = T.groupby(["strategy", "exit"], sort=False).apply(stats)
print(out.round(2).to_string())
L = T[(T.strategy == "LIVE_BUYS") & (T.exit.str.startswith("L0"))]
print("\ncheck L0 in R:", round(((L.ret + 0.4) / L.risk_pct).mean(), 3))
