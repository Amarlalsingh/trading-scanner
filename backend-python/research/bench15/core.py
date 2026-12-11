"""15-year test bench: data, features, exit engine, strategy signals.

Every trade: signal on bar t's close, buy at bar t+1's open. Close-based exit rules are checked on the
close of a completed daily / weekly / monthly bar and sold at the next open. Stops are intraday.
"""
import glob, os, sys
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
from app import fno_setups as fs  # noqa: E402

DATA = os.environ.get("BENCH15_DATA", os.path.join(HERE, "data"))      # fetch.py writes here
FILES = sorted(glob.glob(DATA + "/data15/*.csv")) + sorted(glob.glob(DATA + "/data15_ex/*.csv"))


def out(name):
    """Path for an intermediate result (pickles live next to the data)."""
    return os.path.join(DATA, name)
WARM = 260
COST = 0.4   # % round trip: STT 0.1% x2, stamp/exchange/brokerage, slippage at the open
BREAKS = {"MOTILALOFS": ["2024-01-01"], "PATANJALI": ["2020-01-27"], "VEDL": ["2026-04-30"], "TMPV": ["2025-10-14"],
          "ABFRL": ["2025-05-22"], "RAYMOND": ["2024-07-11", "2025-05-14"], "CDSL": ["2017-07-03"], "TRENT": ["2026-01-01"],
          "POLICYBZR": ["2026-09-24"], "ADANIENT": ["2015-06-03"], "STAR": ["2024-12-06"], "UNITECH": ["2015-06-03"]}


# ---------------------------------------------------------------- data
def segments(path):
    """Yield (segment name, is_former_fno, raw frame); corporate-action breaks split a stock."""
    s = os.path.basename(path)[:-4]
    raw = pd.read_csv(path)
    raw.columns = [x.strip().lower() for x in raw.columns]
    cuts = [0] + [int((raw.date < b).sum()) for b in BREAKS.get(s, [])] + [len(raw)]
    for i in range(len(cuts) - 1):
        seg = raw.iloc[cuts[i]:cuts[i + 1]].reset_index(drop=True)
        if len(seg) >= WARM + 30:
            yield (s if i == 0 else f"{s}~{i}"), ("data15_ex" in path), seg


def smma(x, n):
    return pd.Series(x).ewm(alpha=1 / n, adjust=False).mean().to_numpy()


def rsi(c, n=14):
    d = np.diff(c, prepend=np.nan)
    up = pd.Series(np.clip(d, 0, None)).ewm(alpha=1 / n, adjust=False).mean()
    dn = pd.Series(np.clip(-d, 0, None)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 - 100 / (1 + up / dn)).to_numpy()


def supertrend(h, l, c, n, m):
    tr = np.maximum.reduce([h - l, np.abs(h - np.roll(c, 1)), np.abs(l - np.roll(c, 1))]); tr[0] = h[0] - l[0]
    atr = smma(tr, n); mid = (h + l) / 2
    ub, lb = mid + m * atr, mid - m * atr
    fub, flb, st = ub.copy(), lb.copy(), np.full(len(c), np.nan); up = True
    for i in range(1, len(c)):
        fub[i] = ub[i] if (ub[i] < fub[i - 1] or c[i - 1] > fub[i - 1]) else fub[i - 1]
        flb[i] = lb[i] if (lb[i] > flb[i - 1] or c[i - 1] < flb[i - 1]) else flb[i - 1]
        if up and c[i] < flb[i]: up = False
        elif not up and c[i] > fub[i]: up = True
        st[i] = flb[i] if up else fub[i]
    return st


def alligator_min(h, l, lens, shifts):
    mp = (h + l) / 2
    lines = [pd.Series(smma(mp, n)).shift(s).to_numpy() for n, s in zip(lens, shifts)]
    return np.minimum.reduce(lines), np.maximum.reduce(lines), lines


def periodic(d, freq):
    """Aggregate daily bars to weekly/monthly; return the aggregate and the daily index of each period's last bar."""
    key = d.date.dt.to_period(freq)
    g = d.groupby(key, sort=True)
    a = pd.DataFrame({"open": g.open.first(), "high": g.high.max(), "low": g.low.min(), "close": g.close.last(),
                      "end": d.index.to_series().groupby(key).last()}).reset_index(drop=True)
    return a.iloc[:-1].copy()        # the last period may be incomplete: never treat it as closed


def to_daily(n, ends, vals):
    out = np.full(n, np.nan); out[ends] = vals; return out


def features(seg):
    d = fs.prepare(seg)
    n = len(d); h, l, c = d.high.to_numpy(), d.low.to_numpy(), d.close.to_numpy()
    for k in (10, 20):
        d[f"lo{k}"] = d.low.rolling(k).min().shift(1)
    d["hi20"] = d.high.rolling(20).max().shift(1)
    d["hi252"] = d.high.rolling(252).max().shift(1)
    # bars since the prior 52-week high, and how deep the box below it went
    hh = d.high.to_numpy()
    since = np.full(n, np.nan)
    if n > 253:
        w = np.lib.stride_tricks.sliding_window_view(hh[:-1], 252)          # window ending at t-1
        since[252:] = 251 - w.argmax(axis=1)
    d["since_hi"] = since
    d["lo60"] = d.low.rolling(60).min().shift(1)
    # daily alligator (standard 13/8/5, shifted 8/5/3)
    _, _, (jaw, teeth, lips) = alligator_min(h, l, (13, 8, 5), (8, 5, 3))
    d["jaw"], d["teeth"] = jaw, teeth
    # weekly
    W = periodic(d, "W"); we = W.end.to_numpy()
    d["wend"] = False; d.loc[we, "wend"] = True
    d["w_low1"] = to_daily(n, we, W.low.shift(1).to_numpy())                 # previous week's low
    d["w_low2"] = to_daily(n, we, W.low.shift(2).to_numpy())                 # 2nd previous week's low
    d["w_lowlast2"] = to_daily(n, we, np.minimum(W.low, W.low.shift(1)).to_numpy())  # low of this + last week
    wr = rsi(W.close.to_numpy()); d["w_rsi"] = to_daily(n, we, wr); d["w_rsi_prev"] = to_daily(n, we, np.roll(wr, 1))
    wst103 = supertrend(W.high.to_numpy(), W.low.to_numpy(), W.close.to_numpy(), 10, 3)
    wst84 = supertrend(W.high.to_numpy(), W.low.to_numpy(), W.close.to_numpy(), 8, 4)
    d["w_st103"] = to_daily(n, we, wst103); d["w_st103_prev"] = to_daily(n, we, np.roll(wst103, 1))
    d["w_close_prev"] = to_daily(n, we, W.close.shift(1).to_numpy())
    d["w_st84"] = to_daily(n, we, wst84)
    wmin, _, _ = alligator_min(W.high.to_numpy(), W.low.to_numpy(), (10, 8, 6), (2, 2, 1))
    d["w_allig_min"] = to_daily(n, we, wmin)
    # monthly
    M = periodic(d, "M"); me = M.end.to_numpy()
    d["mend"] = False; d.loc[me, "mend"] = True
    d["m_low2"] = to_daily(n, me, M.low.shift(2).to_numpy())
    mmin, mmax, _ = alligator_min(M.high.to_numpy(), M.low.to_numpy(), (10, 8, 6), (2, 2, 1))
    d["m_allig_min"] = to_daily(n, me, mmin)
    above = (M.close.to_numpy() > mmax) & (M.close > M.open).to_numpy()
    fresh3 = above & np.roll(above, 1) & np.roll(above, 2) & ~np.roll(above, 3)
    fresh3[:13] = False
    d["m_rev3"] = to_daily(n, me, fresh3.astype(float))
    rng = (M.high - M.low).to_numpy(); body = np.abs(M.close - M.open).to_numpy()
    d["m_doji"] = to_daily(n, me, (body <= 0.15 * rng).astype(float))
    d["m_low"] = to_daily(n, me, M.low.to_numpy())
    return d


# ---------------------------------------------------------------- exits
def arrays(d):
    cols = ["open", "high", "low", "close", "lo20", "lo10", "jaw", "teeth", "w_low1", "w_low2", "w_rsi", "w_st84",
            "w_allig_min", "m_low2", "m_allig_min", "m_doji", "m_low"]
    A = {k: d[k].to_numpy(float) for k in cols}
    A["wend"] = d.wend.to_numpy(bool); A["mend"] = d.mend.to_numpy(bool)
    return A


def _hit(rule, A, j, maxc, doji_low):
    c = A["close"][j]
    if rule == "low20":   return c < A["lo20"][j]
    if rule == "low10":   return c < A["lo10"][j]
    if rule == "pct15":   return c <= 0.85 * maxc
    if rule == "pct20":   return c <= 0.80 * maxc
    if rule == "jaw":     return c < A["jaw"][j]
    if rule == "teeth":   return c < A["teeth"][j]
    if A["wend"][j]:
        if rule == "wk_low1":  return c < A["w_low1"][j]
        if rule == "wk_low2":  return c < A["w_low2"][j]
        if rule == "wk_rsi65": return A["w_rsi"][j] < 65
        if rule == "wk_st84":  return c < A["w_st84"][j]
        if rule == "wk_allig": return c < A["w_allig_min"][j]
    if A["mend"][j]:
        if rule == "mo_low2":  return c < A["m_low2"][j]
        if rule == "mo_allig": return c < A["m_allig_min"][j]
        if rule == "mo_doji":  return doji_low is not None and c < doji_low
    return False


def simulate(A, t, stop=None, target_r=None, rules=(), cap=126, stage=None):
    """stage = (gain_pct, rules_after): once a close is gain_pct above entry, `rules_after` replace `rules`."""
    o, h, l, c = A["open"], A["high"], A["low"], A["close"]
    n = len(o)
    if t + 1 >= n: return None
    e = o[t + 1]
    if stop is not None and e <= stop: return None
    tgt = e + target_r * (e - stop) if target_r else None
    maxc, doji_low, active, staged = e, None, list(rules), False
    last = min(n - 1, t + cap)
    for j in range(t + 1, last + 1):
        if stop is not None and l[j] <= stop:
            return j, min(o[j], stop), "stop"
        if tgt is not None and h[j] >= tgt:
            return j, max(o[j], tgt), "target"
        maxc = max(maxc, c[j])
        if A["mend"][j] and doji_low is None and A["m_doji"][j] == 1:
            doji_low = A["m_low"][j]
        if stage and not staged and c[j] >= e * (1 + stage[0] / 100):
            active, staged = list(stage[1]), True
        if j < n - 1:
            for r in active:
                if _hit(r, A, j, maxc, doji_low):
                    return j + 1, o[j + 1], r
    if last == t + cap: return last, c[last], "time"
    return last, c[last], "open"          # still held when the data ends: marked at the last close


# ---------------------------------------------------------------- trader strategies (signals)
def trader_signals(d):
    """Return {strategy: [(t, stop or None, score)]}. score = 12-1 month momentum, used only for ranking."""
    n = len(d); c, l = d.close.to_numpy(), d.low.to_numpy()
    mom = d.mom12.fillna(-9).to_numpy()
    out = {"ATH52_BREAKOUT": [], "REVERSAL_MONTHLY": [], "MOMENTUM_WRSI70": [], "SWING_BREAKOUT": [], "SUPERTREND_WEEKLY": []}
    hi252, since, lo60 = d.hi252.to_numpy(), d.since_hi.to_numpy(), d.lo60.to_numpy()
    wlast2 = pd.Series(d.w_lowlast2.to_numpy()).ffill().to_numpy()   # low of the last 2 completed weeks
    hi20, jaw = d.hi20.to_numpy(), d.jaw.to_numpy()
    rev3, wend = d.m_rev3.to_numpy(), d.wend.to_numpy(bool)
    wr, wrp, wst, wstp, wcp = (d[k].to_numpy() for k in ("w_rsi", "w_rsi_prev", "w_st103", "w_st103_prev", "w_close_prev"))
    for t in range(WARM, n - 1):
        # 1) 52-week-high breakout after a time correction (prior high >= 60 bars old, box <= 30% deep);
        #    stop = low of the last 2 weekly candles; skip if that stop is more than 15% away
        if c[t] > hi252[t] and c[t - 1] <= hi252[t - 1] and since[t] >= 60 and lo60[t] >= 0.70 * hi252[t]:
            st = min(wlast2[t], l[t])
            if np.isfinite(st) and (c[t] - st) / c[t] <= 0.15:
                out["ATH52_BREAKOUT"].append((t, st, mom[t]))
        # 2) reversal: 3 fresh green monthly candles above all alligator lines (10,8,6 shifted 2,2,1)
        if rev3[t] == 1:
            out["REVERSAL_MONTHLY"].append((t, None, mom[t]))
        # 3) momentum: weekly RSI(14) crosses above 70
        if wend[t] and wr[t] > 70 and wrp[t] <= 70:
            out["MOMENTUM_WRSI70"].append((t, None, mom[t]))
        # 4) swing: fresh close above the 20-day high; stop at the daily alligator jaw
        if c[t] > hi20[t] and c[t - 1] <= hi20[t - 1] and np.isfinite(jaw[t]) and jaw[t] < c[t]:
            out["SWING_BREAKOUT"].append((t, jaw[t], mom[t]))
        # 5) weekly close crosses above supertrend(10,3)
        if wend[t] and c[t] > wst[t] and wcp[t] <= wstp[t]:
            out["SUPERTREND_WEEKLY"].append((t, None, mom[t]))
    return out


# exit sets per strategy:  name -> kwargs for simulate (stop is taken from the signal when use_stop)
LIVE_EXITS = {
    "L0 now: SL / 4R / 42d":                 dict(target_r=4, rules=(), cap=42),
    "L1 SL + 20d low, 126d":                 dict(rules=("low20",), cap=126),
    "L2 SL + 20d low, no time limit":        dict(rules=("low20",), cap=750),
    "L3 L2, after +30%: wk close<prev wk low": dict(rules=("low20",), cap=750, stage=(30, ("wk_low1",))),
    "L4 L2, after +40%: wk close<prev wk low": dict(rules=("low20",), cap=750, stage=(40, ("wk_low1",))),
    "L5 L2, after +30%: wk close<2nd prev wk low": dict(rules=("low20",), cap=750, stage=(30, ("wk_low2",))),
    "L6 L2, after +30%: 15% off top":        dict(rules=("low20",), cap=750, stage=(30, ("pct15",))),
    "L7 SL + 15% off top":                   dict(rules=("pct15",), cap=750),
}
TRADER_EXITS = {
    "ATH52_BREAKOUT": {
        "T: SL + 15% off top":               dict(rules=("pct15",), cap=750),
        "T: SL + monthly close<2nd prev low": dict(rules=("mo_low2",), cap=750),
        "T: SL + monthly alligator":         dict(rules=("mo_allig",), cap=750),
        "T: SL + monthly doji break":        dict(rules=("mo_doji",), cap=750),
        "T: SL + any (15%/mo low2/doji)":    dict(rules=("pct15", "mo_low2", "mo_doji"), cap=750),
        "ours: SL + 20d low":                dict(rules=("low20",), cap=750),
    },
    "REVERSAL_MONTHLY": {
        "T: monthly alligator or 15% off top": dict(rules=("mo_allig", "pct15"), cap=750),
        "T: weekly alligator or 15% off top":  dict(rules=("wk_allig", "pct15"), cap=750),
        "ours: 20d low":                     dict(rules=("low20",), cap=750),
    },
    "MOMENTUM_WRSI70": {
        "T: wk RSI<65 or 15% or wk 2nd low": dict(rules=("wk_rsi65", "pct15", "wk_low2"), cap=750),
        "T: wk RSI<65 only":                 dict(rules=("wk_rsi65",), cap=750),
        "T: 15% off top only":               dict(rules=("pct15",), cap=750),
        "ours: 20d low":                     dict(rules=("low20",), cap=750),
    },
    "SWING_BREAKOUT": {
        "T: SL jaw, exit close<jaw":         dict(rules=("jaw",), cap=750),
        "T: SL jaw, exit close<teeth":       dict(rules=("teeth",), cap=750),
        "ours: SL jaw + 20d low":            dict(rules=("low20",), cap=750),
    },
    "SUPERTREND_WEEKLY": {
        "T: wk close<supertrend(8,4)":       dict(rules=("wk_st84",), cap=750),
        "ours: 20d low":                     dict(rules=("low20",), cap=750),
    },
}
