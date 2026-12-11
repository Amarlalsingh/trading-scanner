"""Portfolio replay: fixed capital, N equal-weight slots, ranked signals, costs already inside each trade's ret."""
import sys, numpy as np, pandas as pd
from concurrent.futures import ProcessPoolExecutor
import core
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30); pd.set_option("display.max_rows", 80); pd.set_option("display.max_colwidth", 46)

def closes():
    C = {}
    for p in core.FILES:
        for seg, ex, raw in core.segments(p):
            C[seg] = pd.Series(raw.close.to_numpy(float), index=pd.to_datetime(raw.date))
    return pd.DataFrame(C).sort_index()

def run(args):
    key, g, N, CL = args
    g = g.sort_values(["entry_date", "score"], ascending=[True, False])
    by_entry = {d: x for d, x in g.groupby("entry_date")}
    dates = CL.index[(CL.index >= "2011-01-01")]
    cash, eq0 = 1_000_000.0, 1_000_000.0
    held = {}                    # seg -> (alloc, entry_px, exit_date, ret, why)
    curve, taken, skipped = [], 0, 0
    for dt in dates:
        # rule-based exits at today's open (decided on yesterday's close)
        for s in [s for s, h in held.items() if h[2] == dt and h[4] not in ("stop", "target")]:
            a, e, _, r, _ = held.pop(s); cash += a * (1 + r / 100)
        # entries at today's open
        if dt in by_entry:
            for x in by_entry[dt].itertuples():
                if x.seg in held: continue
                if len(held) >= N: skipped += 1; continue
                equity = cash + sum(h[0] * CL.at[dt, s] / h[1] if np.isfinite(CL.at[dt, s]) else h[0] for s, h in held.items())
                a = min(equity / N, cash)
                if a < equity / N * 0.5: skipped += 1; continue
                cash -= a; held[x.seg] = (a, x.entry, pd.Timestamp(x.exit_date), x.ret, x.why); taken += 1
        # intraday exits (stop / target) and end-of-data marks
        for s in [s for s, h in held.items() if h[2] == dt]:
            a, e, _, r, _ = held.pop(s); cash += a * (1 + r / 100)
        val = cash
        for s, h in held.items():
            px = CL.at[dt, s]
            val += h[0] * (px / h[1]) if np.isfinite(px) else h[0]
        curve.append((dt, val, 1 - cash / val))
    E = pd.DataFrame(curve, columns=["date", "val", "invested"]).set_index("date")
    yrs = (E.index[-1] - E.index[0]).days / 365.25
    cagr = (E.val.iloc[-1] / eq0) ** (1 / yrs) - 1
    dd = (E.val / E.val.cummax() - 1).min()
    yr = E.val.resample("YE").last().pct_change(); yr.iloc[0] = E.val.resample("YE").last().iloc[0] / eq0 - 1
    return key, N, dict(CAGR=cagr * 100, maxDD=dd * 100, final_lakh=E.val.iloc[-1] / 1e5, invested=E.invested.mean() * 100,
                        taken=taken, skipped=skipped, worst_yr=yr.min() * 100, yrs_pos=f"{(yr > 0).sum()}/{len(yr)}",
                        y2011=yr.iloc[0] * 100, y2018=yr.get(pd.Timestamp("2018-12-31"), np.nan) * 100,
                        y2020=yr.get(pd.Timestamp("2020-12-31"), np.nan) * 100), yr

if __name__ == "__main__":
    T = pd.read_pickle(core.out("trades.pkl")); T = T[~T.strategy.isin(["LIVE_WATCH", "LIVE_AB_OVERFLOW"])]
    T["entry_date"] = pd.to_datetime(T.entry_date)
    CL = closes()
    Ns = [int(x) for x in sys.argv[1:]] or [10]
    jobs = [((s, x), g, N, CL) for (s, x), g in T.groupby(["strategy", "exit"], sort=False) for N in Ns]
    with ProcessPoolExecutor(8) as ex: R = list(ex.map(run, jobs))
    out = pd.DataFrame({(k[0], k[1], N): m for k, N, m, _ in R}).T
    print(out.round(1).to_string())
    pd.to_pickle({(k[0], k[1], N): yr for k, N, _, yr in R}, core.out(f"port_years_{'_'.join(map(str, Ns))}.pkl"))
    ix = pd.read_csv(core.out("index15.csv"), parse_dates=["Date"]).set_index("Date")["^NSEI"].dropna()
    ix = ix[ix.index >= "2011-01-01"]; y = (ix.index[-1] - ix.index[0]).days / 365.25
    print(f"\nNifty 50 (price only, no dividends): CAGR {((ix.iloc[-1] / ix.iloc[0]) ** (1 / y) - 1) * 100:.1f}%  maxDD {(ix / ix.cummax() - 1).min() * 100:.1f}%")
