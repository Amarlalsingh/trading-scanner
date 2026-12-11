"""F&O long setups: support/trendline bounces, reversals and breakouts.

Built from chart examples (KALYANKJIL, TITAN, INDHOTEL, BIOCON, COFORGE,
SONACOMS, PAYTM, ANGELONE) and tuned on 2024-2025 F&O data, validated on
2026 data that tuning never saw (scripts/fno_setups_backtest.py).

What the tests showed, and why the code looks like this:

* Patterns on their own are no better than any strong up-day. They pay when
  the stock is volatile (ATR >= 3.4% of price) and beating the F&O median
  over the last 5 sessions (tier A), or when a calmer stock gaps up 1%+ on
  the signal day (tier B). Everything else is shown as WATCH only.
* Exit: structural stop, 4R target, up to 42 sessions. Trailing stops and
  EMA exits did worse - they shake out of the big moves.
* Dropped after testing: washout/capitulation reversals (lost money out of
  sample), "quiet breakout" RSI filters and Bollinger squeezes (no edge here).
* An EMA ride (MCX / LAURUSLABS style) is shown as context, not a buy signal:
  on its own it made money in 2024-25 and lost in 2026.

One detect() serves both the live scan (last bar) and the backtest (every bar).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

MIN_BARS = 150
K = 5                     # bars each side for a swing high / low

# Tier rules (see module docstring).
TIER_A_ATR_PCT = 3.4
TIER_A_RS5 = 1.5          # 5-day return minus the F&O median, in % points
TIER_B_GAP_PCT = 1.0

EXIT_RULE = {"entry": "next_open", "target_r": 4.0, "t1_r": 2.0, "max_days": 42}

LABELS = {
    "SUPPORT_BOUNCE": "Horizontal support bounce",
    "TRENDLINE_SUPPORT": "Rising trendline bounce",
    "FALLING_TL_BREAKOUT": "Falling trendline breakout",
    "REVERSAL_123": "1-2-3 trend reversal",
    "BASE_BREAKOUT": "Base breakout on volume",
}
# Which setup's stop is used when several fire on one bar (the order the backtest used).
PRIORITY = ["SUPPORT_BOUNCE", "TRENDLINE_SUPPORT", "FALLING_TL_BREAKOUT", "REVERSAL_123", "BASE_BREAKOUT"]


# ── Indicators ────────────────────────────────────────────────────────────────

def prepare(df: pd.DataFrame) -> pd.DataFrame:
    d = df[["date", "open", "high", "low", "close", "volume"]].copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d.dropna(subset=["open", "high", "low", "close"]).sort_values("date").reset_index(drop=True)
    c = d["close"]
    for n in (9, 21, 50, 200):
        d[f"e{n}"] = c.ewm(span=n, adjust=False).mean()
    tr = pd.concat([d.high - d.low, (d.high - c.shift()).abs(), (d.low - c.shift()).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    d["rv"] = d.volume / d.volume.rolling(50, min_periods=20).mean().shift(1)
    rng = d.high - d.low
    d["clv"] = ((c - d.low) / rng).where(rng > 0, 0.5)
    d["atr_pct"] = d.atr / c * 100
    d["r5"] = c.pct_change(5) * 100
    d["gap_pct"] = (d.open / c.shift() - 1) * 100
    d["higher_low"] = d.low > d.low.shift()
    d["mom12"] = c.shift(21) / c.shift(252) - 1
    ride = ((c > d.e50).astype(float).rolling(60).mean() >= 0.95) \
        & (d.e50 / d.e50.shift(20) - 1 >= 0.03) \
        & (((d.e9 > d.e21) & (d.e21 > d.e50)).astype(float).rolling(40).mean() >= 0.7)
    d["ema_ride"] = ride
    return d


def _swing_lows(l: np.ndarray, k: int = K) -> np.ndarray:
    n = len(l)
    if n < 2 * k + 1:
        return np.array([], dtype=int)
    w = np.lib.stride_tricks.sliding_window_view(l, 2 * k + 1)
    return np.flatnonzero(l[k:n - k] <= w.min(axis=1)) + k


def _swing_highs(h: np.ndarray, k: int = K) -> np.ndarray:
    n = len(h)
    if n < 2 * k + 1:
        return np.array([], dtype=int)
    w = np.lib.stride_tricks.sliding_window_view(h, 2 * k + 1)
    return np.flatnonzero(h[k:n - k] >= w.max(axis=1)) + k


# ── Detection ─────────────────────────────────────────────────────────────────

@dataclass
class Signal:
    t: int
    setups: List[Tuple[str, dict, float]] = field(default_factory=list)  # (name, info, stop)

    @property
    def stop(self) -> float:
        return min(self.setups, key=lambda x: PRIORITY.index(x[0]))[2]


def detect(d: pd.DataFrame, ts: Optional[Iterable[int]] = None) -> Dict[int, Signal]:
    """Setups confirmed on each bar in ``ts`` (default: the last bar).

    Every rule only looks at bars up to and including t.
    """
    n = len(d)
    if ts is None:
        ts = [n - 1]
    ts = [t for t in ts if 60 <= t < n]
    if not ts:
        return {}
    o, h, l, c = (d[x].to_numpy(float) for x in ("open", "high", "low", "close"))
    atr, rv, clv = d.atr.to_numpy(float), d.rv.to_numpy(float), d.clv.to_numpy(float)
    dates = d.date
    sl, sh = _swing_lows(l), _swing_highs(h)
    out: Dict[int, Signal] = {}

    def add(t, name, info, stop):
        out.setdefault(t, Signal(t)).setups.append((name, info, float(stop)))

    def ds(i):
        return dates.iloc[int(i)].strftime("%d %b %Y")

    for t in ts:
        a_t = atr[t]
        green = c[t] > o[t]

        # 1-2. Bounces: a turn bar (green, strong close, above yesterday's high)
        if green and clv[t] >= 0.55 and c[t] > h[t - 1]:
            a = max(0, t - 5)
            tl = a + int(np.argmin(l[a:t + 1]))
            low = l[tl]
            off = c[t] / low - 1
            drop = 1 - low / h[max(0, tl - 60):tl].max() if tl > 0 else 0
            known = sl[sl + K <= tl - 1]
            stop = low - 0.5 * a_t
            if off <= 0.08:
                band = max(0.03, a_t / c[t])
                prior = [i for i in known if tl - 500 <= i <= tl - 20 and abs(l[i] / low - 1) <= band]
                if len(prior) >= 2 and drop >= 0.08 and c[prior[0]:tl].min() >= low * (1 - 1.5 * band):
                    add(t, "SUPPORT_BOUNCE", {"touches": len(prior) + 1, "first": ds(prior[0]),
                                              "level": float(np.median(l[prior])), "low": float(low)}, stop)
                cands = [i for i in known if tl - 300 <= i <= tl - 15]
                best = None
                for ai in range(len(cands)):
                    for bi in range(ai + 1, len(cands)):
                        A, B = cands[ai], cands[bi]
                        if B - A < 15:
                            continue
                        s = (l[B] - l[A]) / (B - A)
                        if s <= 0:
                            continue
                        line = l[A] + s * (np.arange(A, tl + 1) - A)
                        if (c[A:tl] < line[:-1] - 0.5 * a_t).any() or abs(low - line[-1]) > 0.75 * a_t:
                            continue
                        if best is None or tl - A > best[0]:
                            best = (tl - A, A, line[-1])
                if best and drop >= 0.06:
                    add(t, "TRENDLINE_SUPPORT", {"since": ds(best[1]), "months": best[0] / 21,
                                                 "line": float(best[2]), "low": float(low)}, stop)

        # 3. Falling trendline breakout: lower highs, never closed above, crossed recently
        if green and clv[t] >= 0.5 and rv[t] >= 1.2:
            known = sh[(sh + K <= t - 1) & (sh >= t - 250)]
            best = None
            for ai, A in enumerate(known):
                if h[A] < h[max(0, A - 20):t].max():
                    continue
                for B in known[ai + 1:]:
                    if B - A < 10 or h[B] >= h[A]:
                        continue
                    s = (h[B] - h[A]) / (B - A)
                    line = h[A] + s * (np.arange(A, t + 1) - A)
                    above = c[A:t + 1] > line
                    if not above[-1] or not (~above).any():
                        continue
                    first = int(np.flatnonzero(~above)[-1]) + 1 + A
                    if t - first > 5 or c[t] > line[-1] * 1.08 or above[:first - A].any():
                        continue
                    if 1 - l[A:t].min() / h[A] < 0.12 or t - A < 30:
                        continue
                    if best is None or t - A > best[0]:
                        best = (t - A, A, line[-1], float(h[A]))
            if best:
                sw = l[max(0, t - 20):t].min()
                add(t, "FALLING_TL_BREAKOUT", {"since": ds(best[1]), "months": best[0] / 21, "from": best[3],
                                               "line": float(best[2]), "rvol": float(rv[t])},
                    max(sw, c[t] - 3 * a_t))

        # 4. 1-2-3 reversal: low L1 after a fall, bounce high H, higher low L2, close above H
        if green and clv[t] >= 0.5:
            hs = sh[(sh + K <= t - 1) & (sh >= t - 45)]
            if len(hs):
                H = hs[-1]
                if c[t] > h[H] >= c[t - 1] and t - H > 2:
                    L2 = H + 1 + int(np.argmin(l[H + 1:t]))
                    a = max(0, H - 60)
                    L1 = a + int(np.argmin(l[a:H])) if H > a else None
                    if L1 is not None and l[L2] > l[L1] * 1.01 and L2 - H >= 3:
                        hi = h[max(0, L1 - 120):L1].max() if L1 > 0 else np.nan
                        if np.isfinite(hi) and 1 - l[L1] / hi >= 0.18 and h[H] >= l[L1] * 1.06:
                            add(t, "REVERSAL_123", {"low1": float(l[L1]), "low1_date": ds(L1), "low2": float(l[L2]),
                                                    "pivot": float(h[H]), "fall": (1 - l[L1] / hi) * 100},
                                l[L2] - 0.25 * a_t)

        # 5. Base breakout: close above a 40-120 day range (<= 35% deep) on 2.5x volume
        if rv[t] >= 2.5 and clv[t] >= 0.6:
            for W in (120, 80, 40):
                if t - W < 0:
                    continue
                hi, lo = h[t - W:t].max(), l[t - W:t].min()
                if (hi - lo) / hi <= 0.35 and c[t] > hi >= c[t - 1]:
                    add(t, "BASE_BREAKOUT", {"days": W, "depth": (hi - lo) / hi * 100, "level": float(hi),
                                             "rvol": float(rv[t])}, max(lo, c[t] - 3 * a_t))
                    break
    return out


# ── Tiers, plans, reasons ────────────────────────────────────────────────────

def tier_of(atr_pct: float, rs5: Optional[float], gap_pct: float) -> str:
    if rs5 is not None and atr_pct >= TIER_A_ATR_PCT and rs5 >= TIER_A_RS5:
        return "A"
    if np.isfinite(gap_pct) and gap_pct >= TIER_B_GAP_PCT:
        return "B"
    return "WATCH"


def make_plan(close: float, stop: float) -> Optional[dict]:
    """Reference plan from today's close; the trade is entered at the next open."""
    risk = close - stop
    if not (np.isfinite(risk) and risk > 0):
        return None
    return {"entry": close, "stop": stop, "risk": risk,
            "t1": close + EXIT_RULE["t1_r"] * risk, "t2": close + EXIT_RULE["target_r"] * risk,
            "max_days": EXIT_RULE["max_days"], "risk_pct": risk / close * 100}


def _fmt(p: float) -> str:
    return f"₹{p:,.0f}" if p >= 1000 else f"₹{p:,.2f}"


def _a(months: float) -> str:
    """'a 3-month' / 'an 8-month' / 'an 11-month'."""
    m = f"{months:.0f}"
    return f"{'an' if m.startswith('8') or m in ('11', '18') else 'a'} {m}-month"


def reason(name: str, info: dict) -> str:
    if name == "SUPPORT_BOUNCE":
        return (f"Turned up from {_fmt(info['low'])} at horizontal support near {_fmt(info['level'])}, "
                f"tested {info['touches']}× since {info['first']}")
    if name == "TRENDLINE_SUPPORT":
        return (f"Bounced off {_a(info['months'])} rising trendline from {info['since']} "
                f"(line at {_fmt(info['line'])}, low {_fmt(info['low'])})")
    if name == "FALLING_TL_BREAKOUT":
        return (f"Broke {_a(info['months'])} falling trendline from {_fmt(info['from'])} ({info['since']}) "
                f"at {_fmt(info['line'])} on {info['rvol']:.1f}× avg volume")
    if name == "REVERSAL_123":
        return (f"1-2-3 reversal after a {info['fall']:.0f}% fall: low {_fmt(info['low1'])} ({info['low1_date']}), "
                f"higher low {_fmt(info['low2'])}, closed above the {_fmt(info['pivot'])} swing high")
    if name == "BASE_BREAKOUT":
        return (f"Broke out of a {info['days']}-day base ({info['depth']:.0f}% deep) above {_fmt(info['level'])} "
                f"on {info['rvol']:.1f}× avg volume")
    return LABELS.get(name, name)


# ── Candidates ────────────────────────────────────────────────────────────────

@dataclass
class LongCandidate:
    symbol: str
    t: int
    tier: str
    score: float
    setups: List[dict]
    plan: dict
    context: dict


def rs5_median(frames_last_r5: Iterable[float]) -> float:
    vals = [v for v in frames_last_r5 if v is not None and np.isfinite(v)]
    return float(np.median(vals)) if vals else 0.0


def build_long_candidates(prepared: Dict[str, pd.DataFrame], t_of=None,
                          signals: Optional[Dict[str, Dict[int, Signal]]] = None) -> List[LongCandidate]:
    """Score every symbol with a setup on its scan bar.

    ``prepared``: symbol -> prepare() frame. ``t_of(symbol, d)`` picks the bar
    (default last). ``signals`` may pass precomputed detect() output.
    """
    t_of = t_of or (lambda s, d: len(d) - 1)
    bars = {s: t_of(s, d) for s, d in prepared.items()}
    bars = {s: t for s, t in bars.items() if t is not None and t >= 0}
    med = rs5_median(prepared[s]["r5"].iloc[t] for s, t in bars.items())
    moms = {s: prepared[s]["mom12"].iloc[t] for s, t in bars.items()}
    mom_s = pd.Series({s: v for s, v in moms.items() if np.isfinite(v)})
    mom_rank = mom_s.rank(pct=True).to_dict() if len(mom_s) else {}

    out: List[LongCandidate] = []
    for s, t in bars.items():
        d = prepared[s]
        sig = (signals or {}).get(s, {}).get(t) if signals is not None else detect(d, [t]).get(t)
        if sig is None or not sig.setups:
            continue
        row = d.iloc[t]
        close = float(row.close)
        plan = make_plan(close, sig.stop)
        if plan is None:
            continue
        atr_pct = float(row.atr_pct)
        rs5 = float(row.r5 - med) if np.isfinite(row.r5) else None
        gap = float(row.gap_pct) if np.isfinite(row.gap_pct) else float("nan")
        tier = tier_of(atr_pct, rs5, gap)
        holds = bool(row.higher_low)
        score = {"A": 10.0, "B": 5.0, "WATCH": 0.0}[tier] + (gap >= TIER_B_GAP_PCT) \
            + 0.5 * holds + (rs5 or 0) / 10
        ordered = sorted(sig.setups, key=lambda x: PRIORITY.index(x[0]))
        setups = [{"name": n, "label": LABELS[n], "reason": reason(n, i), "confirmed": True} for n, i, _ in ordered]
        rv = float(row.rv) if np.isfinite(row.rv) else None
        out.append(LongCandidate(
            symbol=s, t=t, tier=tier, score=float(score), setups=setups, plan=plan,
            context={"close": close, "atr_pct": atr_pct, "rs5": rs5, "gap_pct": gap if np.isfinite(gap) else None,
                     "holds_lows": holds, "ema_ride": bool(row.ema_ride), "rvol": rv,
                     "mom_pct": mom_rank.get(s), "date": row.date},
        ))
    out.sort(key=lambda x: x.score, reverse=True)
    return out


def context_lines(ctx: dict, tier: str) -> List[str]:
    """Short plain-English notes on why the setup qualifies."""
    bits = []
    if tier == "A":
        bits.append(f"volatile ({ctx['atr_pct']:.1f}% daily range) and {ctx['rs5']:+.1f} pts vs F&O over 5 days")
    if ctx.get("gap_pct") is not None and ctx["gap_pct"] >= TIER_B_GAP_PCT:
        bits.append(f"gapped up {ctx['gap_pct']:.1f}%")
    if ctx.get("holds_lows"):
        bits.append("held above yesterday's low")
    if ctx.get("ema_ride"):
        bits.append("riding its 21/50 EMAs")
    if ctx.get("mom_pct") is not None and ctx["mom_pct"] >= 0.9:
        bits.append(f"12M momentum top {100 - round(ctx['mom_pct'] * 100) or 1}%")
    return bits


# ── 21 EMA followers ──────────────────────────────────────────────────────────
# Stocks whose own pullbacks to the 21 EMA have held. Tested (2024 - Sep 2026):
# buying the next touch in stocks with >= 3 past touches that held >= 75% of the
# time, exiting on a close 0.5 ATR below the 21 EMA, made +0.21 / +0.15 / +0.26R
# a year - but almost all of it came from three big trends (COCHINSHIP,
# LAURUSLABS, SUZLON); without them it lost. So this is a watch category for
# trend followers, not a Telegram buy.

EMA_RESPECT_MIN = 0.75
EMA_RESPECT_TOUCHES = 3


def ema21_respect(d: pd.DataFrame, lookback: int = 250) -> Optional[dict]:
    """How the stock's last year of 21 EMA pullbacks behaved, as of the last bar.

    Touch = first bar of a pullback whose low comes within 0.25 ATR of the 21 EMA
    after 5+ closes above it. It HELD if, over the next 10 bars, no close fell
    0.5 ATR below the EMA and price took out the touch-day high.
    """
    n = len(d)
    if n < 60:
        return None
    h, l, c = (d[x].to_numpy(float) for x in ("high", "low", "close"))
    e21, atr = d.e21.to_numpy(float), d.atr.to_numpy(float)
    above_prev = np.r_[False, c[:-1] > e21[:-1]]
    run = np.zeros(n, int)
    for i in range(1, n):
        run[i] = run[i - 1] + 1 if above_prev[i] else 0
    zone = l <= e21 + 0.25 * atr
    zcum = np.r_[0, np.cumsum(zone)]
    prior = (zcum[np.arange(n)] - zcum[np.maximum(0, np.arange(n) - 5)]) > 0
    touch = zone & (run >= 5) & ~prior
    t = n - 1
    held = []
    for i in np.flatnonzero(touch):
        if i < t - lookback or i + 10 > t - 1:
            continue
        w = slice(i + 1, i + 11)
        held.append(bool((c[w] >= e21[w] - 0.5 * atr[w]).all() and h[w].max() > h[i]))
    if not held:
        return None
    return {"touches": len(held), "respect": float(np.mean(held)),
            "at_ema_today": bool(touch[t] and c[t] >= e21[t]),
            "close": float(c[t]), "e21": float(e21[t]),
            "dist_pct": float((c[t] / e21[t] - 1) * 100),
            "exit_below": float(e21[t] - 0.5 * atr[t]),
            "above_ema": bool(c[t] > e21[t])}


def ema_followers(prepared: Dict[str, pd.DataFrame]) -> List[dict]:
    """Stocks currently above a 21 EMA they have respected; at-the-EMA ones first."""
    out = []
    for s, d in prepared.items():
        r = ema21_respect(d)
        if not r or r["touches"] < EMA_RESPECT_TOUCHES or r["respect"] < EMA_RESPECT_MIN:
            continue
        if not (r["above_ema"] or r["at_ema_today"]):
            continue
        out.append({"symbol": s, **r})
    out.sort(key=lambda x: (not x["at_ema_today"], x["dist_pct"]))
    return out
