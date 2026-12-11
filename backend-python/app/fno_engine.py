"""F&O daily setup engine.

Finds daily-chart setups that tend to precede sharp moves in NSE F&O
stocks, and turns them into a ranked next-session trade list.

Input is a plain split-adjusted OHLCV DataFrame per symbol
(date, open, high, low, close, volume). No database or network access.

Design
------
* ``prepare`` adds indicators.
* Every detector returns the bars where it fires (``Hits``), so the same
  code drives the live scan (last bar) and the backtest (all bars).
* Bearish setups reuse the bullish detectors on a mirrored price series
  (p' = K / p, highs and lows swapped). A 52-week-high breakout on the
  mirror is a 52-week-low breakdown on the real chart, a falling-trendline
  breakout is a rising-trendline breakdown, an EMA retest from below is an
  EMA rejection, and so on. Each bullish rule has an exact bearish twin.
* ``rank_candidates`` scores symbols cross-sectionally (relative strength
  rank within the universe, setup quality, confluence) and builds a plan:
  buy-stop trigger, ATR-sane stop, 2R / 3R targets.

Setup weights (``LONG_WEIGHTS`` / ``SHORT_WEIGHTS``) and the momentum gate
come from scripts/fno_backtest.py; see its docstring for results.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

MIN_BARS = 130
PIVOT_K = 4  # bars on each side for a swing high/low

# Setup weights by side, from the backtest in scripts/fno_backtest.py
# (forward excess return vs the F&O universe, Jan 2025 - Dec 2026). Coarse on
# purpose: the per-setup differences are small and noisy. 0 = not ranked.
LONG_WEIGHTS: Dict[str, float] = {
    "NEAR_52W_HIGH": 1.0, "GAP_HOLD": 0.9, "BREAKOUT_52W": 0.8,
    "SQUEEZE_BREAKOUT": 0.6, "VOLUME_BREAKOUT": 0.6, "EMA9_RETEST": 0.6,
    "POCKET_PIVOT": 0.5, "EMA21_RETEST": 0.5, "TRENDLINE_BREAKOUT": 0.5,
    "VCP_SETUP": 0.2, "VCP_BREAKOUT": 0.2,
}
SHORT_WEIGHTS: Dict[str, float] = {
    "VOLUME_BREAKOUT": 1.0, "TRENDLINE_BREAKOUT": 0.9, "SQUEEZE_BREAKOUT": 0.7,
    "GAP_HOLD": 0.6, "NEAR_52W_HIGH": 0.6, "POCKET_PIVOT": 0.6, "EMA21_RETEST": 0.5,
    "VCP_SETUP": 0.5, "EMA9_RETEST": 0.3, "VCP_BREAKOUT": 0.3,
    "BREAKOUT_52W": 0.0,  # fresh 52-week lows mean-revert in this universe
}
# Momentum gate: the single most robust effect in the backtest. Longs must be in
# the top 30% of the universe on 12-1 month return, shorts in the bottom 30%.
MIN_MOMENTUM_PCT = 0.70

# Exit rules the plans assume (and the backtest simulates).
EXIT_RULES = {
    "LONG": {"stop_atr": 2.5, "target_r": 3.0, "max_days": 20},
    "SHORT": {"stop_atr": None, "target_r": 2.0, "max_days": 15},
}

# Human labels, long side / short side.
LABELS: Dict[str, Tuple[str, str]] = {
    "BREAKOUT_52W": ("52-week high breakout", "52-week low breakdown"),
    "TRENDLINE_BREAKOUT": ("Falling trendline breakout", "Rising trendline breakdown"),
    "VCP_BREAKOUT": ("VCP breakout", "Inverted VCP breakdown"),
    "VCP_SETUP": ("VCP near pivot", "Inverted VCP near pivot"),
    "VOLUME_BREAKOUT": ("Range breakout on volume", "Range breakdown on volume"),
    "SQUEEZE_BREAKOUT": ("Volatility squeeze breakout", "Volatility squeeze breakdown"),
    "EMA21_RETEST": ("21 EMA retest bounce", "21 EMA rejection"),
    "EMA9_RETEST": ("9 EMA retest bounce", "9 EMA rejection"),
    "POCKET_PIVOT": ("Pocket pivot", "Distribution day off the 21 EMA"),
    "GAP_HOLD": ("Gap up and hold", "Gap down and hold"),
    "NEAR_52W_HIGH": ("Coiling under 52-week high", "Coiling above 52-week low"),
}

# Setups that fired on today's bar (confirmed move) vs. setups waiting for a trigger.
CONFIRMED = {
    "BREAKOUT_52W", "TRENDLINE_BREAKOUT", "VCP_BREAKOUT", "VOLUME_BREAKOUT",
    "SQUEEZE_BREAKOUT", "EMA21_RETEST", "EMA9_RETEST", "POCKET_PIVOT", "GAP_HOLD",
}


# ── Indicators ────────────────────────────────────────────────────────────────

def prepare(df: pd.DataFrame) -> pd.DataFrame:
    """Clean OHLCV and add indicators. Returns a new DataFrame indexed 0..n-1."""
    d = df[["date", "open", "high", "low", "close", "volume"]].copy()
    d["date"] = pd.to_datetime(d["date"])
    for col in ("open", "high", "low", "close", "volume"):
        d[col] = pd.to_numeric(d[col], errors="coerce")
    d = d.dropna(subset=["open", "high", "low", "close"])
    d = d[(d["close"] > 0) & (d["low"] > 0)]
    d = d.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    d["volume"] = d["volume"].fillna(0.0).astype(float)
    # Repair bad prints where open/close sit outside the bar's range.
    d["high"] = d[["high", "open", "close"]].max(axis=1)
    d["low"] = d[["low", "open", "close"]].min(axis=1)

    c, h, l, v = d["close"], d["high"], d["low"], d["volume"]
    for n in (9, 21, 50, 200):
        d[f"ema{n}"] = c.ewm(span=n, adjust=False, min_periods=min(n, 60)).mean()

    prev_c = c.shift(1)
    tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    d["vol50"] = v.rolling(50, min_periods=20).mean().shift(1)
    d["rvol"] = v / d["vol50"].replace(0, np.nan)

    d["hi252"] = h.rolling(252, min_periods=120).max().shift(1)
    d["lo252"] = l.rolling(252, min_periods=120).min().shift(1)
    for n in (10, 20):
        d[f"hi{n}"] = h.rolling(n).max().shift(1)
        d[f"lo{n}"] = l.rolling(n).min().shift(1)

    rng = h - l
    d["clv"] = ((c - l) / rng).where(rng > 0, 0.5)
    sma20 = c.rolling(20).mean()
    sd20 = c.rolling(20).std(ddof=0)
    d["bbw"] = 4 * sd20 / sma20
    d["bbw_pct"] = d["bbw"].rolling(126, min_periods=60).rank(pct=True)
    for n in (21, 63, 126):
        d[f"ret{n}"] = c / c.shift(n) - 1
    # 12-1 month momentum (skip the latest month); 6-1 for shorter histories.
    d["mom12"] = (c.shift(21) / c.shift(252) - 1).fillna(c.shift(21) / c.shift(126) - 1)
    d["near_hi"] = c / h.rolling(252, min_periods=120).max()
    return d


def mirror(df: pd.DataFrame) -> Tuple[pd.DataFrame, float]:
    """Mirror prices (p' = K/p) so bullish detectors find bearish setups.

    K = (last close)^2 keeps mirrored prices near the real price level.
    Map a mirrored price back with ``K / p'``.
    """
    ref = float(pd.to_numeric(df["close"], errors="coerce").dropna().iloc[-1])
    k = ref * ref
    m = df.copy()
    o, h, l, c = (pd.to_numeric(df[col], errors="coerce") for col in ("open", "high", "low", "close"))
    m["open"], m["close"] = k / o, k / c
    m["high"], m["low"] = k / l, k / h
    return m, k


# ── Hit container ─────────────────────────────────────────────────────────────

@dataclass
class Hits:
    name: str
    idx: np.ndarray
    strength: np.ndarray
    stop: np.ndarray
    trigger: np.ndarray
    info: List[dict] = field(default_factory=list)

    @staticmethod
    def empty(name: str) -> "Hits":
        z = np.array([], dtype=float)
        return Hits(name, np.array([], dtype=int), z, z, z, [])

    @staticmethod
    def from_lists(name: str, rows: List[tuple]) -> "Hits":
        if not rows:
            return Hits.empty(name)
        idx, st, sp, tg, info = zip(*rows)
        return Hits(name, np.array(idx, dtype=int), np.array(st, float),
                    np.array(sp, float), np.array(tg, float), list(info))


def _a(d: pd.DataFrame, col: str) -> np.ndarray:
    return d[col].to_numpy(dtype=float)


def _clip01(x):
    return np.clip(x, 0.0, 1.0)


def _from_mask(name: str, d: pd.DataFrame, mask: np.ndarray, strength: np.ndarray,
               stop: np.ndarray, trigger: np.ndarray,
               info_fn: Callable[[int], dict]) -> Hits:
    mask = np.nan_to_num(mask.astype(float), nan=0.0).astype(bool)
    mask[:MIN_BARS] = False
    idx = np.flatnonzero(mask & np.isfinite(stop) & np.isfinite(trigger))
    return Hits(name, idx, np.nan_to_num(strength[idx], nan=0.0), stop[idx], trigger[idx],
                [info_fn(i) for i in idx])


def _swing_highs(h: np.ndarray, k: int = PIVOT_K) -> np.ndarray:
    """Indices i where h[i] is the highest of h[i-k .. i+k]. Known at bar i+k."""
    n = len(h)
    if n < 2 * k + 1:
        return np.array([], dtype=int)
    win = np.lib.stride_tricks.sliding_window_view(h, 2 * k + 1)
    centre = h[k:n - k]
    return np.flatnonzero(centre >= win.max(axis=1)) + k


# ── Detectors (long side; short side = same detectors on the mirror) ─────────

def det_breakout_52w(d: pd.DataFrame) -> Hits:
    c, h, l = _a(d, "close"), _a(d, "high"), _a(d, "low")
    hi, rv, clv, atr = _a(d, "hi252"), _a(d, "rvol"), _a(d, "clv"), _a(d, "atr")
    prev_c = np.r_[np.nan, c[:-1]]
    with np.errstate(invalid="ignore"):
        mask = (c > hi) & (prev_c <= hi) & (rv >= 1.5) & (clv >= 0.5)
    stop = np.minimum(l, hi) - 0.5 * atr
    strength = 0.6 * _clip01((rv - 1.5) / 2.5) + 0.4 * clv

    def info(i: int) -> dict:
        lo = max(0, i - 252)
        age = int(i - (lo + int(np.argmax(h[lo:i]))))
        return {"level": hi[i], "rvol": rv[i], "clv": clv[i], "base_days": age}

    return _from_mask("BREAKOUT_52W", d, mask, strength, stop, h * 1.001, info)


def det_near_52w_high(d: pd.DataFrame) -> Hits:
    """Tight action just under the 52-week high: buy-stop at the high."""
    c, h, l = _a(d, "close"), _a(d, "high"), _a(d, "low")
    hi, bbp, atr = _a(d, "hi252"), _a(d, "bbw_pct"), _a(d, "atr")
    e21, e50 = _a(d, "ema21"), _a(d, "ema50")
    lo10 = pd.Series(l).rolling(10).min().to_numpy()
    with np.errstate(invalid="ignore"):
        mask = (c >= hi * 0.97) & (h < hi) & (bbp <= 0.35) & (c > e21) & (e21 > e50)
    stop = lo10 - 0.2 * atr
    strength = 0.5 * _clip01((0.35 - bbp) / 0.35) + 0.5 * _clip01(1 - (hi - c) / (0.03 * hi))
    return _from_mask("NEAR_52W_HIGH", d, mask, strength, stop, hi * 1.002,
                      lambda i: {"level": hi[i], "bbw_pct": bbp[i]})


def det_volume_breakout(d: pd.DataFrame) -> Hits:
    """Close above a tight 20-day range on >= 2x volume."""
    c, h, l = _a(d, "close"), _a(d, "high"), _a(d, "low")
    hi20, lo20, rv, clv, atr = _a(d, "hi20"), _a(d, "lo20"), _a(d, "rvol"), _a(d, "clv"), _a(d, "atr")
    prev_c = np.r_[np.nan, c[:-1]]
    width = (hi20 - lo20) / c
    with np.errstate(invalid="ignore"):
        mask = ((c > hi20) & (prev_c <= hi20) & (rv >= 2.0) & (clv >= 0.6)
                & (width <= np.maximum(0.15, 4 * atr / c)))
    stop = np.minimum(l, hi20) - 0.5 * atr
    strength = 0.5 * _clip01((rv - 2.0) / 3.0) + 0.3 * clv + 0.2 * _clip01((0.15 - width) / 0.10)
    return _from_mask("VOLUME_BREAKOUT", d, mask, strength, stop, h * 1.001,
                      lambda i: {"level": hi20[i], "rvol": rv[i], "width": width[i]})


def det_squeeze_breakout(d: pd.DataFrame) -> Hits:
    """Bollinger width in the bottom decile of 6 months, then a range break."""
    c, h = _a(d, "close"), _a(d, "high")
    hi10, lo10, rv, clv, atr = _a(d, "hi10"), _a(d, "lo10"), _a(d, "rvol"), _a(d, "clv"), _a(d, "atr")
    bbp = d["bbw_pct"].shift(1).rolling(5).min().to_numpy()
    prev_c = np.r_[np.nan, c[:-1]]
    with np.errstate(invalid="ignore"):
        mask = (bbp <= 0.10) & (c > hi10) & (prev_c <= hi10) & (rv >= 1.3) & (clv >= 0.6)
    stop = np.maximum(lo10 - 0.1 * atr, c - 2.5 * atr)
    strength = 0.4 * _clip01((0.10 - bbp) / 0.10) + 0.3 * _clip01((rv - 1.3) / 2) + 0.3 * clv
    return _from_mask("SQUEEZE_BREAKOUT", d, mask, strength, stop, h * 1.001,
                      lambda i: {"level": hi10[i], "rvol": rv[i], "bbw_pct": bbp[i]})


def _ema_retest(d: pd.DataFrame, which: int) -> Hits:
    """Uptrend pullback that tags the 9 or 21 EMA, then a strong bounce bar."""
    o, c, h, l = _a(d, "open"), _a(d, "close"), _a(d, "high"), _a(d, "low")
    e9, e21, e50 = _a(d, "ema9"), _a(d, "ema21"), _a(d, "ema50")
    atr, clv, rv = _a(d, "atr"), _a(d, "clv"), _a(d, "rvol")
    hs, ls, cs = pd.Series(h), pd.Series(l), pd.Series(c)
    e50_prev = np.r_[np.full(10, np.nan), e50[:-10]]
    hi20 = hs.rolling(20).max().to_numpy()
    hi60 = hs.rolling(60).max().to_numpy()
    low3 = ls.rolling(3).min().to_numpy()
    min_close5 = cs.rolling(5).min().to_numpy()
    prev_c = np.r_[np.nan, c[:-1]]
    pull_vol = pd.Series(rv).shift(1).rolling(3).mean().to_numpy()
    depth = 1 - low3 / hi20

    with np.errstate(invalid="ignore"):
        trend = (e21 > e50) & (e50 > e50_prev) & (c > e50) & (hi20 >= hi60 * 0.97)
        confirm = (c > e9) & (c > prev_c) & (c > o) & (clv >= 0.55)
        # Still close to the EMA it bounced from; a bounce that already ran is not a retest entry.
        confirm &= c <= (e21 if which == 21 else e9) + 2.0 * atr
        if which == 21:
            touch = (low3 <= e21 + 0.25 * atr) & (low3 >= e21 - 1.5 * atr) & (min_close5 >= e50)
            mask = trend & confirm & touch & (depth >= 0.03) & (depth <= 0.20)
        else:
            touch = (low3 <= e9 + 0.15 * atr) & (low3 > e21 + 0.25 * atr) & (e9 > e21)
            mask = trend & confirm & touch & (depth >= 0.02) & (depth <= 0.12)
    # Only the first bounce bar of a retest.
    mask = mask & ~np.r_[False, mask[:-1]]
    stop = low3 - 0.25 * atr
    slope = _clip01((e21 / np.r_[np.full(10, np.nan), e21[:-10]] - 1) / 0.05)
    strength = 0.35 * clv + 0.35 * _clip01((1.2 - pull_vol) / 0.6) + 0.3 * np.nan_to_num(slope)
    ema = e21 if which == 21 else e9
    name = "EMA21_RETEST" if which == 21 else "EMA9_RETEST"
    return _from_mask(name, d, mask, strength, stop, h * 1.001,
                      lambda i: {"ema": ema[i], "low": low3[i], "pull_vol": pull_vol[i],
                                 "depth": depth[i], "rvol": rv[i]})


def det_ema21_retest(d: pd.DataFrame) -> Hits:
    return _ema_retest(d, 21)


def det_ema9_retest(d: pd.DataFrame) -> Hits:
    return _ema_retest(d, 9)


def det_pocket_pivot(d: pd.DataFrame) -> Hits:
    """Up day whose volume beats every down-day volume of the prior 10 bars, near the 21 EMA."""
    c, h, l, v = _a(d, "close"), _a(d, "high"), _a(d, "low"), _a(d, "volume")
    e21, e50, atr, clv = _a(d, "ema21"), _a(d, "ema50"), _a(d, "atr"), _a(d, "clv")
    prev_c = np.r_[np.nan, c[:-1]]
    down_vol = pd.Series(np.where(c < prev_c, v, 0.0))
    max_down10 = down_vol.rolling(10).max().shift(1).to_numpy()
    with np.errstate(invalid="ignore"):
        mask = ((c > prev_c) & (v > max_down10) & (max_down10 > 0) & (e21 > e50) & (c > e21)
                & (c <= e21 + 1.5 * atr) & (clv >= 0.5) & (c > e50))
    stop = np.minimum(l, e21) - 0.5 * atr
    strength = 0.5 * clv + 0.5 * _clip01((v / np.maximum(max_down10, 1) - 1) / 1.5)
    return _from_mask("POCKET_PIVOT", d, mask, strength, stop, h * 1.001,
                      lambda i: {"ema": e21[i], "vol_vs_down": v[i] / max(max_down10[i], 1)})


def det_gap_hold(d: pd.DataFrame) -> Hits:
    """Gap above yesterday's high that holds into the close on heavy volume."""
    o, c, h = _a(d, "open"), _a(d, "close"), _a(d, "high")
    rv, clv, atr = _a(d, "rvol"), _a(d, "clv"), _a(d, "atr")
    prev_h = np.r_[np.nan, h[:-1]]
    with np.errstate(invalid="ignore"):
        mask = (o >= prev_h * 1.01) & (c >= o) & (rv >= 2.0) & (clv >= 0.5)
    stop = prev_h - 0.25 * atr
    gap = o / prev_h - 1
    strength = 0.4 * _clip01((rv - 2) / 3) + 0.3 * clv + 0.3 * _clip01(gap / 0.05)
    return _from_mask("GAP_HOLD", d, mask, strength, stop, h * 1.001,
                      lambda i: {"gap": gap[i], "rvol": rv[i], "level": prev_h[i]})


def det_trendline_breakout(d: pd.DataFrame, min_len: int = 30, max_len: int = 250, from_t: int = 0) -> Hits:
    """Close through a falling resistance line drawn across swing highs.

    The line starts at a dominant swing high (the highest point from there to
    today) and is the tightest line above every later swing high. It must not
    have been closed above before today.
    """
    o, c, h, l = _a(d, "open"), _a(d, "close"), _a(d, "high"), _a(d, "low")
    atr, rv, clv = _a(d, "atr"), _a(d, "rvol"), _a(d, "clv")
    n = len(d)
    piv = _swing_highs(h)
    prev_c = np.r_[np.nan, c[:-1]]
    with np.errstate(invalid="ignore"):
        cand = np.flatnonzero((c > prev_c) & (rv >= 1.2) & (clv >= 0.5))
    rows = []
    for t in cand:
        if t < max(MIN_BARS, 60, from_t):
            continue
        avail = piv[piv + PIVOT_K <= t - 1]
        anchors = avail[(avail >= t - max_len) & (avail <= t - min_len)]
        best = None
        for a in anchors:
            if h[a] < h[a:t].max():
                continue
            later = avail[(avail >= a + 8) & (avail <= t - 3)]
            if len(later) == 0:
                continue
            slopes = (h[later] - h[a]) / (later - a)
            s = float(slopes.max())
            if s >= 0:
                continue
            xs = np.arange(a, t + 1)
            line = h[a] + s * (xs - a)
            if np.any(c[a + 1:t] > line[1:-1]):
                continue
            lt, lprev = line[-1], line[-2]
            if not (c[t] > lt and c[t - 1] <= lprev):
                continue
            drop = 1 - lt / h[a]
            if drop < 0.06:
                continue
            dist = np.abs(h[later] - (h[a] + s * (later - a)))
            touches = 1 + int((dist <= 0.5 * atr[later]).sum())
            key = (touches, t - a)
            if best is None or key > best[0]:
                best = (key, a, s, lt, touches)
        if best is None:
            continue
        _, a, s, lt, touches = best
        span = t - a
        stop = max(float(l[max(0, t - 4):t + 1].min()) - 0.2 * atr[t], c[t] - 3 * atr[t])
        strength = (0.35 * min(1, (touches - 2) / 2) + 0.25 * min(1, span / 120)
                    + 0.2 * min(1, max(0, (rv[t] - 1.2) / 1.8)) + 0.2 * clv[t])
        rows.append((t, strength, stop, h[t] * 1.001,
                     {"level": lt, "anchor_price": h[a], "anchor_date": d["date"].iloc[a],
                      "touches": touches, "span": span, "rvol": rv[t]}))
    return Hits.from_lists("TRENDLINE_BREAKOUT", rows)


def _zigzag(h: np.ndarray, l: np.ndarray, start: int, end: int, thr: float) -> List[Tuple[int, float, str]]:
    """Swing points from a starting high at ``start`` through ``end`` (inclusive)."""
    pts: List[Tuple[int, float, str]] = [(start, h[start], "H")]
    mode = "down"
    ext_i, ext_p = start, l[start]
    for i in range(start + 1, end + 1):
        if mode == "down":
            if h[i] > pts[-1][1] and pts[-1][2] == "H" and ext_p >= pts[-1][1] * (1 - thr):
                pts[-1] = (i, h[i], "H")
                ext_i, ext_p = i, l[i]
                continue
            if l[i] < ext_p:
                ext_i, ext_p = i, l[i]
            if h[i] >= ext_p * (1 + thr):
                pts.append((ext_i, ext_p, "L"))
                mode, ext_i, ext_p = "up", i, h[i]
        else:
            if h[i] > ext_p:
                ext_i, ext_p = i, h[i]
            if l[i] <= ext_p * (1 - thr):
                pts.append((ext_i, ext_p, "H"))
                mode, ext_i, ext_p = "down", i, l[i]
    # Close the open leg.
    if mode == "down" and ext_i > pts[-1][0]:
        pts.append((ext_i, ext_p, "L"))
    elif mode == "up" and ext_i > pts[-1][0]:
        pts.append((ext_i, ext_p, "H"))
    return pts


def _vcp(d: pd.DataFrame, from_t: int = 0) -> Tuple[Hits, Hits]:
    """Minervini-style volatility contraction: 2+ shrinking pullbacks, drying volume."""
    c, h, l, v = _a(d, "close"), _a(d, "high"), _a(d, "low"), _a(d, "volume")
    e50, e200, hi252, lo252 = _a(d, "ema50"), _a(d, "ema200"), _a(d, "hi252"), _a(d, "lo252")
    atr, rv, clv, vol50 = _a(d, "atr"), _a(d, "rvol"), _a(d, "clv"), _a(d, "vol50")
    with np.errstate(invalid="ignore"):
        cand = np.flatnonzero((c > e50) & (e50 > e200) & (c >= 0.75 * hi252) & (c >= 1.25 * lo252))
    brk, setup = [], []
    for t in cand:
        if t < max(MIN_BARS, from_t):
            continue
        w0 = t - 65
        a = w0 + int(np.argmax(h[w0:t]))
        if t - a < 15:
            continue
        thr = max(0.03, float(atr[t] / c[t]))
        pts = _zigzag(h, l, a, t - 1, thr)
        depths, highs, lows = [], [], []
        for p, q in zip(pts, pts[1:]):
            if p[2] == "H" and q[2] == "L":
                depths.append(1 - q[1] / p[1])
                highs.append(p[1])
                lows.append(q[1])
        if len(depths) < 2:
            continue
        if not (0.08 <= depths[0] <= 0.40):
            continue
        if any(depths[i] > depths[i - 1] * 1.15 for i in range(1, len(depths))):
            continue
        if depths[-1] > min(0.10, depths[0] * 0.6):
            continue
        dry = float(v[t - 10:t].mean() / vol50[t]) if vol50[t] > 0 else 9.0
        if dry > 0.85:
            continue
        pivot, last_low = highs[-1], lows[-1]
        stop = last_low - 0.2 * atr[t]
        info = {"pivot": pivot, "depths": [round(x * 100, 1) for x in depths],
                "dry": dry, "base_days": int(t - a), "rvol": rv[t]}
        s = 0.4 * min(1, (len(depths) - 1) / 3) + 0.3 * max(0, min(1, (0.85 - dry) / 0.45)) \
            + 0.3 * max(0, min(1, (0.10 - depths[-1]) / 0.08))
        if c[t] > pivot and c[t - 1] <= pivot and rv[t] >= 1.4 and clv[t] >= 0.5:
            brk.append((t, s, stop, h[t] * 1.001, info))
        elif pivot * 0.96 <= c[t] <= pivot:
            setup.append((t, s, stop, pivot * 1.002, info))
    return Hits.from_lists("VCP_BREAKOUT", brk), Hits.from_lists("VCP_SETUP", setup)


DETECTORS: List[Callable[[pd.DataFrame], Hits]] = [
    det_breakout_52w, det_near_52w_high, det_volume_breakout, det_squeeze_breakout,
    det_ema21_retest, det_ema9_retest, det_pocket_pivot, det_gap_hold,
]


def detect_all(d: pd.DataFrame, only_last: bool = False) -> List[Hits]:
    """Run every detector on a prepared frame.

    ``only_last`` keeps only hits on the last bar (the live scan) and lets the
    loop-based detectors skip history.
    """
    if len(d) < MIN_BARS:
        return []
    from_t = len(d) - 1 if only_last else 0
    out = [fn(d) for fn in DETECTORS]
    out.append(det_trendline_breakout(d, from_t=from_t))
    out.extend(_vcp(d, from_t=from_t))
    if only_last:
        last = len(d) - 1
        trimmed = []
        for hts in out:
            keep = hts.idx == last
            trimmed.append(Hits(hts.name, hts.idx[keep], hts.strength[keep], hts.stop[keep],
                                hts.trigger[keep], [x for x, k in zip(hts.info, keep) if k]))
        out = trimmed
    return out


# ── Per-symbol scan ───────────────────────────────────────────────────────────

@dataclass
class SymbolScan:
    symbol: str
    side: str                  # LONG or SHORT
    d: pd.DataFrame            # prepared frame (mirrored for SHORT)
    k: Optional[float]         # mirror constant for SHORT, None for LONG
    hits: List[Hits]

    def real(self, p: float) -> float:
        return float(self.k / p) if self.k else float(p)


def scan_symbol(symbol: str, df: pd.DataFrame, only_last: bool = True,
                sides: Tuple[str, ...] = ("LONG", "SHORT")) -> List[SymbolScan]:
    """Long and/or short scans for one symbol.

    Live longs now come from app/fno_setups.py; this engine still provides
    the short side (and the long side for comparison backtests).
    """
    out = []
    long_d = prepare(df)
    if len(long_d) < MIN_BARS:
        return out
    if "LONG" in sides:
        out.append(SymbolScan(symbol, "LONG", long_d, None, detect_all(long_d, only_last)))
    if "SHORT" not in sides:
        return out
    m, k = mirror(long_d[["date", "open", "high", "low", "close", "volume"]])
    short_d = prepare(m)
    out.append(SymbolScan(symbol, "SHORT", short_d, k, detect_all(short_d, only_last)))
    return out


# ── Trade plan ────────────────────────────────────────────────────────────────

def make_plan(d: pd.DataFrame, t: int, trigger: float, stop: float, side: str = "LONG") -> Optional[dict]:
    """Entry/stop/targets in the frame's own price space (mirror for shorts).

    Longs use a fixed 2.5 ATR stop: in the backtest, tighter structural stops
    on long setups were hit by noise often enough to erase the edge. Shorts
    keep the setup's structural stop, held between 0.75 and 2.5 ATR.
    """
    atr = float(d["atr"].iloc[t])
    if not (np.isfinite(atr) and atr > 0 and np.isfinite(trigger) and np.isfinite(stop)):
        return None
    rule = EXIT_RULES[side]
    if rule["stop_atr"]:
        risk = rule["stop_atr"] * atr
    else:
        risk = min(max(trigger - stop, 0.75 * atr), 2.5 * atr)
    tr = rule["target_r"]
    return {"entry": trigger, "stop": trigger - risk, "risk": risk,
            "t1": trigger + 2 * risk if tr > 2 else trigger + 1.5 * risk,
            "t2": trigger + tr * risk, "max_days": rule["max_days"]}


# ── Ranking ───────────────────────────────────────────────────────────────────

def _side_label(name: str, side: str) -> str:
    lab = LABELS.get(name, (name, name))
    return lab[0] if side == "LONG" else lab[1]


def _fmt(p: float) -> str:
    return f"₹{p:,.0f}" if p >= 1000 else f"₹{p:,.2f}"


def _reason(scan: SymbolScan, hts: Hits, j: int) -> str:
    """One plain-English line explaining why a setup fired."""
    info = hts.info[j]
    side, name = scan.side, hts.name
    up = side == "LONG"
    R = scan.real
    rvol = info.get("rvol")
    vol_txt = f" on {rvol:.1f}× avg volume" if rvol and np.isfinite(rvol) else ""
    if name == "BREAKOUT_52W":
        months = info["base_days"] / 21
        when = f"; first new {'high' if up else 'low'} in {months:.0f} months" if months >= 2 else ""
        return (f"Closed {'above' if up else 'below'} the 52-week {'high' if up else 'low'} "
                f"{_fmt(R(info['level']))}{vol_txt}{when}")
    if name == "NEAR_52W_HIGH":
        return (f"Tight coil within 3% of the 52-week {'high' if up else 'low'} {_fmt(R(info['level']))}; "
                f"Bollinger width in the bottom {info['bbw_pct'] * 100:.0f}% of 6 months")
    if name == "TRENDLINE_BREAKOUT":
        since = pd.Timestamp(info["anchor_date"]).strftime("%d %b")
        return (f"Broke a {info['span'] / 21:.0f}-month {'falling' if up else 'rising'} trendline "
                f"from {_fmt(R(info['anchor_price']))} ({since}, {info['touches']} touches) "
                f"at {_fmt(R(info['level']))}{vol_txt}")
    if name in ("VCP_BREAKOUT", "VCP_SETUP"):
        depths = " → ".join(f"{x:.0f}%" for x in info["depths"])
        act = "Broke out of" if name == "VCP_BREAKOUT" else "Sitting just under the pivot of"
        if not up:
            act = "Broke down from" if name == "VCP_BREAKOUT" else "Sitting just above the pivot of"
        return (f"{act} a {info['base_days']}-day volatility contraction ({depths}), "
                f"pivot {_fmt(R(info['pivot']))}, volume dried up to {info['dry']:.1f}× avg")
    if name == "VOLUME_BREAKOUT":
        return (f"{'Broke above' if up else 'Broke below'} a {info['width'] * 100:.0f}%-wide 20-day range "
                f"at {_fmt(R(info['level']))}{vol_txt}")
    if name == "SQUEEZE_BREAKOUT":
        return (f"Volatility squeeze released {'up' if up else 'down'}: Bollinger width hit a 6-month low, "
                f"now {'through' if up else 'below'} the 10-day range {_fmt(R(info['level']))}{vol_txt}")
    if name in ("EMA21_RETEST", "EMA9_RETEST"):
        p = 21 if name == "EMA21_RETEST" else 9
        pv = info.get("pull_vol")
        dry = f"; pullback volume {pv:.1f}× avg" if pv and np.isfinite(pv) else ""
        if up:
            return (f"Uptrend pullback of {info['depth'] * 100:.0f}% tagged the {p} EMA "
                    f"({_fmt(R(info['ema']))}) and bounced with a strong close{dry}")
        return (f"Downtrend rally of {info['depth'] * 100:.0f}% into the {p} EMA "
                f"({_fmt(R(info['ema']))}) was rejected with a weak close{dry}")
    if name == "POCKET_PIVOT":
        return (f"Pocket pivot near the 21 EMA: {'up' if up else 'down'}-day volume "
                f"{info['vol_vs_down']:.1f}× the biggest {'down' if up else 'up'}-day of the last 10 sessions")
    if name == "GAP_HOLD":
        return (f"Gapped {'up' if up else 'down'} {abs(info['gap']) * 100:.1f}% "
                f"{'over' if up else 'under'} yesterday's {'high' if up else 'low'} and held{vol_txt}")
    return _side_label(name, side)


def _plain(scan: SymbolScan, hts: Hits, j: int) -> str:
    """Telegram one-liner in plain words (no jargon, no dates, at most one price)."""
    info = hts.info[j]
    name, up = hts.name, scan.side == "LONG"
    R = scan.real
    rvol = info.get("rvol")
    vol = f", on {rvol:.1f}× normal volume" if rvol and np.isfinite(rvol) and rvol >= 1.5 else ""
    hl = "high" if up else "low"
    if name == "BREAKOUT_52W":
        return f"Closed at a new 52-week {hl}, {'above' if up else 'below'} {_fmt(R(info['level']))}{vol}"
    if name == "NEAR_52W_HIGH":
        return (f"Moving in a tight range just {'below' if up else 'above'} its 52-week {hl} of "
                f"{_fmt(R(info['level']))}; a break {'up' if up else 'down'} would start the next leg")
    if name == "TRENDLINE_BREAKOUT":
        return (f"Broke {'above the falling' if up else 'below the rising'} line that "
                f"{'capped' if up else 'supported'} it for {info['span'] / 21:.0f} months{vol}")
    if name == "VCP_BREAKOUT":
        return (f"Swings narrowed for {info['base_days']} days, then it broke "
                f"{'above' if up else 'below'} {_fmt(R(info['pivot']))}")
    if name == "VCP_SETUP":
        return (f"Swings narrowing for {info['base_days']} days, just {'under' if up else 'above'} "
                f"{_fmt(R(info['pivot']))}")
    if name == "VOLUME_BREAKOUT":
        return f"Broke {'above' if up else 'below'} its 20-day range at {_fmt(R(info['level']))}{vol}"
    if name == "SQUEEZE_BREAKOUT":
        return f"After a very quiet spell, broke {'above' if up else 'below'} its 10-day range{vol}"
    if name in ("EMA21_RETEST", "EMA9_RETEST"):
        p = 21 if name == "EMA21_RETEST" else 9
        if up:
            return f"In an uptrend, dipped {info['depth'] * 100:.0f}% to its {p} EMA and bounced"
        return f"In a downtrend, bounced {info['depth'] * 100:.0f}% up to its {p} EMA and was sold again"
    if name == "POCKET_PIVOT":
        return (f"Heavy {'buying' if up else 'selling'} near its 21 EMA: today's volume beat every "
                f"{'down' if up else 'up'} day of the last 2 weeks")
    if name == "GAP_HOLD":
        return (f"Opened {abs(info['gap']) * 100:.1f}% {'above' if up else 'below'} yesterday's {hl} "
                f"and stayed there")
    return _side_label(name, scan.side)


@dataclass
class Candidate:
    symbol: str
    side: str
    t: int
    score: float
    primary: str
    setups: List[dict]
    plan: dict
    context: dict


def rs_score_series(d: pd.DataFrame) -> pd.Series:
    """Blended 1/3/6-month return, shown as the RS rank."""
    r21, r63, r126 = d["ret21"], d["ret63"], d["ret126"]
    r63 = r63.fillna(r126).fillna(r21)
    return 0.5 * r63 + 0.3 * r126.fillna(r63) + 0.2 * r21.fillna(r63)


def cross_sectional(scans: List["SymbolScan"], t_of: Callable[["SymbolScan"], int]
                    ) -> Dict[Tuple[str, str], Dict[str, float]]:
    """Percentile ranks (0..1) within each side: 12-1 momentum and RS.

    On the SHORT side the frame is mirrored, so a high rank means a weak stock.
    """
    raw: Dict[str, Dict[Tuple[str, str], float]] = {"mom_pct": {}, "rs_pct": {}}
    for s in scans:
        t = t_of(s)
        if t is None or t < 0:
            continue
        for key, val in (("mom_pct", s.d["mom12"].iloc[t]), ("rs_pct", rs_score_series(s.d).iloc[t])):
            if np.isfinite(val):
                raw[key][(s.symbol, s.side)] = float(val)
    out: Dict[Tuple[str, str], Dict[str, float]] = {}
    for key, vals in raw.items():
        for side in ("LONG", "SHORT"):
            keys = [k for k in vals if k[1] == side]
            if keys:
                ranks = pd.Series([vals[k] for k in keys]).rank(pct=True).to_numpy()
                for k, r in zip(keys, ranks):
                    out.setdefault(k, {})[key] = float(r)
    return out


def build_candidates(scans: List[SymbolScan], t_of: Optional[Callable[[SymbolScan], int]] = None,
                     ranks: Optional[Dict[Tuple[str, str], Dict[str, float]]] = None,
                     min_momentum: float = MIN_MOMENTUM_PCT) -> List[Candidate]:
    """Group hits per (symbol, side) at the scan bar into scored candidates.

    ``t_of`` picks the bar to evaluate (default: last bar). Momentum and RS are
    ranked across all scans passed in, per side, unless ``ranks`` is given.
    Score = best setup + confluence + 12-1 momentum rank (+ nearness to the
    52-week high for longs) + trend; same formula the backtest replays.
    """
    t_of = t_of or (lambda s: len(s.d) - 1)
    if ranks is None:
        ranks = cross_sectional(scans, t_of)

    out: List[Candidate] = []
    for s in scans:
        t = t_of(s)
        if t is None or t < 0:
            continue
        rk = ranks.get((s.symbol, s.side), {})
        mom = rk.get("mom_pct")
        if mom is None or mom < min_momentum:
            continue
        weights = LONG_WEIGHTS if s.side == "LONG" else SHORT_WEIGHTS
        fired = []
        for hts in s.hits:
            pos = np.flatnonzero(hts.idx == t)
            if len(pos):
                j = int(pos[0])
                w = weights.get(hts.name, 0.0)
                if w > 0:
                    fired.append((w * (0.6 + 0.4 * float(hts.strength[j])), hts, j))
        if not fired:
            continue
        fired.sort(key=lambda x: x[0], reverse=True)
        top_val, top_h, _ = fired[0]
        # Prefer a confirmed setup's trigger/stop when one exists.
        conf = [f for f in fired if f[1].name in CONFIRMED]
        src = conf[0] if conf else fired[0]
        plan = make_plan(s.d, t, float(src[1].trigger[src[2]]), float(src[1].stop[src[2]]), s.side)
        if plan is None:
            continue

        d = s.d
        c, e50, e200, atr = (float(d[col].iloc[t]) for col in ("close", "ema50", "ema200", "atr"))
        trend = 1.0 if c > e50 > e200 else 0.0
        near = 0.0
        if s.side == "LONG":
            nh = float(d["near_hi"].iloc[t])
            near = float(np.clip((nh - 0.85) / 0.15, 0, 1)) if np.isfinite(nh) else 0.0
        confluence = sum(f[0] for f in fired[1:4])
        score = top_val + 0.35 * confluence + 1.5 * mom + 0.5 * near + 0.2 * trend

        setups = [{"name": f[1].name, "label": _side_label(f[1].name, s.side),
                   "reason": _reason(s, f[1], f[2]), "short": _plain(s, f[1], f[2]),
                   "confirmed": f[1].name in CONFIRMED}
                  for f in fired]
        R = s.real
        real_plan = {"entry": R(plan["entry"]), "stop": R(plan["stop"]),
                     "t1": R(plan["t1"]), "t2": R(plan["t2"]), "max_days": plan["max_days"]}
        real_plan["risk_pct"] = abs(real_plan["entry"] - real_plan["stop"]) / real_plan["entry"] * 100
        rv = float(d["rvol"].iloc[t])
        nh_real = float(d["near_hi"].iloc[t]) if s.side == "LONG" else None
        out.append(Candidate(
            symbol=s.symbol, side=s.side, t=t, score=float(score), primary=top_h.name,
            setups=setups, plan=real_plan,
            context={"close": R(c), "mom_pct": mom, "rs_pct": rk.get("rs_pct"), "trend": trend,
                     "rvol": rv if np.isfinite(rv) else None, "atr_pct": atr / c * 100,
                     "near_high_pct": (1 - nh_real) * 100 if nh_real and np.isfinite(nh_real) else None,
                     "date": d["date"].iloc[t]},
        ))
    out.sort(key=lambda x: x.score, reverse=True)
    return out


def market_regime(frames: Dict[str, pd.DataFrame]) -> dict:
    """Breadth of the F&O universe: share of stocks above their 50 / 200 EMA."""
    above50 = above200 = total = 0
    for d in frames.values():
        if len(d) < 60:
            continue
        c = float(d["close"].iloc[-1])
        total += 1
        above50 += c > float(d["ema50"].iloc[-1])
        above200 += c > float(d["ema200"].iloc[-1])
    if not total:
        return {"above50_pct": None, "above200_pct": None, "label": "unknown"}
    p50, p200 = above50 / total * 100, above200 / total * 100
    label = "strong" if p50 >= 60 else "weak" if p50 < 40 else "mixed"
    return {"above50_pct": round(p50), "above200_pct": round(p200), "label": label, "stocks": total}
