"""F&O long setups: support/trendline bounces, reversals and breakouts,
plus a weekly-RSI momentum list.

Built from chart examples (KALYANKJIL, TITAN, INDHOTEL, BIOCON, COFORGE,
SONACOMS, PAYTM, ANGELONE), tuned on 2024-2025 F&O data, then re-tested as a
portfolio over 2011-2026 (289 current and former F&O stocks, 10 equal slots,
0.4% round-trip costs; scripts in research/bench15).

What the tests showed, and why the code looks like this:

* Patterns pay when the stock is volatile (ATR >= 3.4% of price) and beating
  the F&O median over 5 sessions (tier A), or when it gaps up 1%+ (tier B).
  Over 15 years the tiers matter less than over 2024-26, but they cost nothing.
* Buys only when the stock closes above its 200 EMA. Without it the system
  stays fully invested through bear markets (-39% in 2011, -43% in 2018).
* Stop: the lowest low of the last 10 sessions, for every setup. Over
  2011-2026 the setups' own stops did no better per trade (11.3% vs 11.4%)
  and worse as a portfolio (27% vs 30% a year); one rule is also easier to
  check. Tighter stops (2 ATR, 8%) got shaken out and did worse.
* Exit: the stop, then sell on a close 15% below the highest close
  since entry. No target, no time limit. A 4R target / 42 sessions halved the
  return; tighter trails (weekly lows, 21 EMA) cut the big winners short.
* Weekly momentum (a trader's rule that tested best on its own): buy when the
  weekly RSI(14) closes above 70 after being at or below it, sell when a
  weekly close has RSI under 65.
* Both buys and weekly-momentum entries only in stocks on the month's top-60
  momentum list (the Nifty200 Momentum 30 score: 6- and 12-month returns over
  1-year volatility), rebuilt at each month-end close. It lifted buys from about
  23% to 27% a year and momentum from 22% to 25%. Refreshing it daily, weekly or
  every 2 weeks did worse than monthly.
* Dropped after testing: washout reversals, "quiet breakout" RSI filters,
  Bollinger squeezes. The EMA ride is context only.

One detect() serves both the live scan (last bar) and the backtest (every bar).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd
from app import nse_calendar

MIN_BARS = 150
K = 5                     # bars each side for a swing high / low

# Tier rules (see module docstring).
TIER_A_ATR_PCT = 3.4
TIER_A_RS5 = 1.5          # 5-day return minus the F&O median, in % points
TIER_B_GAP_PCT = 1.0

TREND_EMA = 200           # buys only above this EMA
STOP_LOOKBACK = 10        # stop = lowest low of the last 10 sessions (incl. the signal day)
EXIT_RULE = {"entry": "next_open", "stop": "lowest low of the last 10 sessions", "trail_pct": 15.0, "target": None, "max_days": None,
             "filter": "above the 200 EMA and on the month's top-60 momentum list"}

# Weekly momentum (see module docstring).
MOM_LIST_SIZE = 60        # buys and momentum entries only in the month's 60 strongest F&O stocks
MOM_RSI_IN = 70.0
MOM_RSI_OUT = 65.0
MOM_MIN_WEEKS = 30
MOM_RULE = {"entry": "next_open", "buy": "weekly RSI(14) closes above 70 (was <= 70)",
            "sell": "weekly close with RSI(14) under 65", "stop": None,
            "filter": "only stocks on the month's top-60 momentum list"}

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

def tier_of(atr_pct: float, rs5: Optional[float], gap_pct: float, above_trend: bool = True,
            in_list: bool = True) -> str:
    if not (above_trend and in_list):
        return "WATCH"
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
    return {"entry": close, "stop": stop, "risk": risk, "risk_pct": risk / close * 100,
            "trail_pct": EXIT_RULE["trail_pct"]}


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


def short_reason(name: str, info: dict) -> str:
    """Plain-English one-liner for Telegram: no jargon, no dates, at most one price."""
    if name == "SUPPORT_BOUNCE":
        return f"Bounced off {_fmt(info['level'])}, a price where it turned up {info['touches']} times before"
    if name == "TRENDLINE_SUPPORT":
        return f"Bounced off the rising line joining its higher lows of the last {info['months']:.0f} months"
    if name == "FALLING_TL_BREAKOUT":
        return (f"Broke above the falling line that capped it for {info['months']:.0f} months, "
                f"on {info['rvol']:.1f}× normal volume")
    if name == "REVERSAL_123":
        return (f"Fell {info['fall']:.0f}%, held a higher low, and closed above its last peak "
                f"of {_fmt(info['pivot'])}: the fall looks over")
    if name == "BASE_BREAKOUT":
        return (f"Broke above {_fmt(info['level'])} after {info['days']} days moving sideways, "
                f"on {info['rvol']:.1f}× normal volume")
    return LABELS.get(name, name)


# ── Monthly momentum list ─────────────────────────────────────────────────────

class MomentumList:
    """Monthly top-N momentum list over the F&O universe.

    Score (Nifty200 Momentum 30 method): mean of the cross-sectional z-scores of
    6-month and 12-month return, each divided by 1-year volatility. Rebuilt at
    each month-end close; the list in force on a day is the last one built at or
    before that day's close.
    """

    def __init__(self, prepared: Dict[str, pd.DataFrame], size: int = MOM_LIST_SIZE):
        self.size = size
        cl = pd.DataFrame({s: pd.Series(d.close.to_numpy(float), index=pd.DatetimeIndex(d.date))
                           for s, d in prepared.items()}).sort_index()
        idx = cl.index
        months = pd.Series(idx, index=idx).groupby(idx.to_period("M")).last()
        ends = list(months.iloc[:-1]) if len(months) else []
        if len(idx):                     # the current month counts once its last weekday is in
            last = idx[-1]
            if (last + pd.offsets.BDay(1)).month != last.month:
                ends.append(last)
        lr = np.log(cl).diff()
        vol = lr.rolling(251, min_periods=200).std() * np.sqrt(252)
        ok = cl.rolling(250).count() >= 200
        m6 = ((cl / cl.shift(126) - 1) / vol).where(ok)
        m12 = ((cl / cl.shift(252) - 1) / vol).where(ok)
        both = m6.notna() & m12.notna()
        m6, m12 = m6.where(both).loc[ends], m12.where(both).loc[ends]
        z = lambda m: m.sub(m.mean(axis=1), axis=0).div(m.std(axis=1), axis=0)
        score = (z(m6) + z(m12)) / 2
        self.ranks = score.rank(axis=1, ascending=False)
        self.ranks = self.ranks[self.ranks.notna().sum(axis=1) >= size]
        self.dates = self.ranks.index

    def _row(self, day) -> Optional[pd.Series]:
        i = self.dates.searchsorted(pd.Timestamp(day), side="right") - 1
        return self.ranks.iloc[i] if i >= 0 else None

    def rank(self, symbol: str, day) -> Optional[int]:
        row = self._row(day)
        if row is None:
            return None
        v = row.get(symbol)
        return int(v) if v is not None and np.isfinite(v) else None

    def has(self, symbol: str, day) -> bool:
        r = self.rank(symbol, day)
        return r is not None and r <= self.size

    def current(self) -> dict:
        if not len(self.dates):
            return {"as_of": None, "size": self.size, "symbols": []}
        row = self.ranks.iloc[-1].dropna().sort_values()
        return {"as_of": self.dates[-1].date().isoformat(), "size": self.size,
                "symbols": list(row.index[: self.size])}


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
                          signals: Optional[Dict[str, Dict[int, Signal]]] = None,
                          mom_list: Optional[MomentumList] = None) -> List[LongCandidate]:
    """Score every symbol with a setup on its scan bar.

    ``prepared``: symbol -> prepare() frame. ``t_of(symbol, d)`` picks the bar
    (default last). ``signals`` may pass precomputed detect() output.
    ``mom_list``: the monthly momentum list; None builds it from ``prepared``.
    """
    mom_list = mom_list if mom_list is not None else MomentumList(prepared)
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
        stop = float(d.low.iloc[max(0, t - STOP_LOOKBACK + 1):t + 1].min())
        plan = make_plan(close, stop)
        if plan is None:
            continue
        atr_pct = float(row.atr_pct)
        rs5 = float(row.r5 - med) if np.isfinite(row.r5) else None
        gap = float(row.gap_pct) if np.isfinite(row.gap_pct) else float("nan")
        above_trend = bool(np.isfinite(row[f"e{TREND_EMA}"]) and close > row[f"e{TREND_EMA}"])
        list_rank = mom_list.rank(s, row.date)
        in_list = list_rank is not None and list_rank <= mom_list.size
        tier = tier_of(atr_pct, rs5, gap, above_trend, in_list)
        holds = bool(row.higher_low)
        score = {"A": 10.0, "B": 5.0, "WATCH": 0.0}[tier] + (gap >= TIER_B_GAP_PCT) \
            + 0.5 * holds + (rs5 or 0) / 10
        ordered = sorted(sig.setups, key=lambda x: PRIORITY.index(x[0]))
        setups = [{"name": n, "label": LABELS[n], "reason": reason(n, i), "short": short_reason(n, i),
                   "confirmed": True} for n, i, _ in ordered]
        rv = float(row.rv) if np.isfinite(row.rv) else None
        out.append(LongCandidate(
            symbol=s, t=t, tier=tier, score=float(score), setups=setups, plan=plan,
            context={"close": close, "atr_pct": atr_pct, "rs5": rs5, "gap_pct": gap if np.isfinite(gap) else None,
                     "holds_lows": holds, "ema_ride": bool(row.ema_ride), "rvol": rv,
                     "mom_pct": mom_rank.get(s), "date": row.date, "above_trend": above_trend,
                     "in_list": in_list, "list_rank": list_rank, "list_size": mom_list.size},
        ))
    out.sort(key=lambda x: x.score, reverse=True)
    return out


def track_buys(prepared: Dict[str, pd.DataFrame], posted: Dict[str, Iterable[str]]) -> List[dict]:
    """Every daily buy we posted on Telegram, followed under the exit rule.

    ``posted``: symbol -> the trading dates (ISO) whose close the posted BUY came from. A pick that was never
    posted is not a position: nobody was told to buy it, so nobody must be told to sell it. Prices, stops and
    exits are recomputed from the price data, so a later split changes nothing. One position per stock: a stock
    posted again while still held is a repeat of that position, not a new one. Each position: symbol, pick_date,
    entry (next open), stop, high_close, trail_level (a close below it sells), gain_pct, days, times (buy days
    while held) and status:
      OPEN    still held after today's close
      SELL    today's close is 15% below the highest close: sell at the next open
      STOPPED the stop traded today
      CLOSED  exited before today (exit_date, exit_px, ret_pct)
    Today's buys are not included (they start at the next open).
    """
    picks: Dict[str, List[Tuple[pd.Timestamp, int, float]]] = {}
    for s, dates in posted.items():
        d = prepared.get(s)
        if d is None:
            continue
        idx = pd.DatetimeIndex(d.date)
        for day in sorted({pd.Timestamp(x) for x in dates}):
            t = int(idx.searchsorted(day))
            if t < len(d) - 1 and idx[t] == day:
                stop = float(d.low.iloc[max(0, t - STOP_LOOKBACK + 1):t + 1].min())
                picks.setdefault(s, []).append((day, t, stop))
    trail = 1 - EXIT_RULE["trail_pct"] / 100
    out: List[dict] = []
    for s, ps in picks.items():
        d = prepared[s]
        o, l, c = (d[k].to_numpy(float) for k in ("open", "low", "close"))
        dates = d.date.to_numpy()
        n = len(d)
        cur = None                                   # (position dict, decision bar of the exit or None)
        for day, t, stop in ps:
            if cur is not None and (cur[1] is None or cur[1] > t):
                cur[0]["times"] += 1                 # picked again while held
                continue
            entry = o[t + 1]
            if t + 1 >= n or entry <= stop:
                continue
            maxc, hit, why = entry, None, None
            for j in range(t + 1, n):
                if l[j] <= stop:
                    hit, why = j, "stop"
                    break
                maxc = max(maxc, c[j])
                if c[j] <= trail * maxc:
                    hit, why = j, "trail"
                    break
            p = {"symbol": s, "pick_date": day.date().isoformat(), "entry": float(entry), "stop": float(stop),
                 "high_close": float(maxc), "trail_level": float(trail * maxc), "times": 1,
                 "days": int((hit if hit is not None else n - 1) - t)}
            if hit is None:
                p.update(status="OPEN", gain_pct=float((c[-1] / entry - 1) * 100))
            elif hit == n - 1:
                px = min(o[hit], stop) if why == "stop" else c[hit]
                p.update(status="STOPPED" if why == "stop" else "SELL", gain_pct=float((px / entry - 1) * 100))
            else:
                px = min(o[hit], stop) if why == "stop" else o[hit + 1]
                ex = dates[hit] if why == "stop" else dates[hit + 1]
                p.update(status="CLOSED", why=why, exit_date=pd.Timestamp(ex).date().isoformat(), exit_px=float(px),
                         ret_pct=float((px / entry - 1) * 100), gain_pct=float((px / entry - 1) * 100))
            out.append(p)
            cur = (p, hit)
    return out


def repeats_of(positions: List[dict], symbols: Iterable[str]) -> Dict[str, dict]:
    """Today's buys that are still held from an earlier pick (status OPEN).

    Over 2011-2026, 56% of buy signals were such repeats; they did no better than
    first picks (11.8% vs 11.4% a trade), so this is a label only."""
    want = set(symbols)
    return {p["symbol"]: {"first_date": p["pick_date"], "entry": p["entry"], "stop": p["stop"],
                          "gain_pct": p["gain_pct"], "times": p["times"] + 1}
            for p in positions if p["status"] == "OPEN" and p["symbol"] in want}


def context_lines(ctx: dict, tier: str) -> List[str]:
    """Short plain-English notes on why the setup qualifies."""
    bits = []
    if not ctx.get("above_trend", True):
        bits.append(f"below its {TREND_EMA} EMA, so not a buy")
    if ctx.get("in_list") is False:
        bits.append(f"not among this month's {ctx.get('list_size', MOM_LIST_SIZE)} strongest F&O stocks, so not a buy")
    elif ctx.get("list_rank"):
        bits.append(f"#{ctx['list_rank']} on this month's momentum list")
    if tier == "A":
        bits.append(f"volatile ({ctx['atr_pct']:.1f}% daily range) and {ctx['rs5']:+.1f} pts vs F&O over 5 days")
    if ctx.get("gap_pct") is not None and ctx["gap_pct"] >= TIER_B_GAP_PCT:
        bits.append(f"gapped up {ctx['gap_pct']:.1f}%")
    if ctx.get("holds_lows"):
        bits.append("held above yesterday's low")
    if ctx.get("ema_ride"):
        bits.append("riding its 21/50 EMAs")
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


# ── Turnaround watch ──────────────────────────────────────────────────────────
# First close back above the 200 EMA after the stock spent >= 80% of the previous
# 120 sessions below it and fell 25%+ from its 1-year high (COFORGE Jun 2026,
# SONACOMS Nov 2025). Tested 2011-2026 as buys with the live exit: 36% win,
# median trade -6.5%, about 3% of trades doubled; 10% a year on its own and it
# did not improve the live buys when added. So it is a research shortlist for
# the site, not a Telegram buy.

TURN_LOOKBACK = 120
TURN_BELOW_SHARE = 0.8
TURN_MIN_FALL = 25.0
TURN_RECENT = 15           # list signals from the last 15 sessions


def turnaround_watch(prepared: Dict[str, pd.DataFrame], mom_list: Optional[MomentumList] = None) -> List[dict]:
    """Stocks that reclaimed their 200 EMA after a long fall in the last few weeks and are still above it."""
    out = []
    for s, d in prepared.items():
        n = len(d)
        if n < 260:
            continue
        c, l = d.close.to_numpy(float), d.low.to_numpy(float)
        e200 = d[f"e{TREND_EMA}"].to_numpy(float)
        hi = pd.Series(d.high.to_numpy(float)).rolling(252, min_periods=120).max().to_numpy()
        below = pd.Series((c < e200).astype(float)).rolling(TURN_LOOKBACK).mean().to_numpy()
        for t in range(n - 1, max(n - 1 - TURN_RECENT, 1), -1):
            if not (c[t] > e200[t] and c[t - 1] <= e200[t - 1]):
                continue
            fall = (1 - c[t] / hi[t]) * 100
            if below[t - 1] >= TURN_BELOW_SHARE and fall >= TURN_MIN_FALL:
                if c[-1] > e200[-1]:
                    low = float(np.min(l[max(0, t - 252):t + 1]))
                    stop = float(np.min(l[max(0, t - 19):t + 1]))
                    out.append({"symbol": s, "signal_date": d.date.iloc[t].date().isoformat(), "days_ago": n - 1 - t,
                                "close": float(c[-1]), "signal_close": float(c[t]), "e200": float(e200[-1]),
                                "fall_pct": float(fall), "off_low_pct": float((c[-1] / low - 1) * 100),
                                "since_signal_pct": float((c[-1] / c[t] - 1) * 100), "stop": stop,
                                "list_rank": mom_list.rank(s, d.date.iloc[-1]) if mom_list is not None else None})
                break
    out.sort(key=lambda x: x["days_ago"])
    return out


# ── Weekly momentum ───────────────────────────────────────────────────────────
# Buy when a weekly close lifts RSI(14) above 70 from at or below it; sell when a
# weekly close has RSI under 65. 2011-2026, 10 equal slots, costs included:
# about 22% a year, worst fall -28%, worst year -11% (Nifty: 9.5%, -38%).
# Trades last about 7 weeks; 38% win, winners average +23%, losers -6%.

def weekly_rsi(close: np.ndarray, n: int = 14) -> np.ndarray:
    diff = np.diff(close, prepend=np.nan)
    up = pd.Series(np.clip(diff, 0, None)).ewm(alpha=1 / n, adjust=False).mean()
    dn = pd.Series(np.clip(-diff, 0, None)).ewm(alpha=1 / n, adjust=False).mean()
    return (100 - 100 / (1 + up / dn)).to_numpy()


def weekly_bars(d: pd.DataFrame) -> pd.DataFrame:
    """Completed weekly bars (Mon-Fri). The current week counts as complete once its last trading day
    is in (Friday, or Thursday before a Friday holiday; see app/nse_calendar)."""
    key = d.date.dt.to_period("W")
    g = d.groupby(key, sort=True)
    w = pd.DataFrame({"open": g.open.first(), "close": g.close.last(),
                      "end": d.index.to_series().groupby(key).last()}).reset_index(drop=True)
    if len(w) and not nse_calendar.is_week_last_session(d.date.iloc[-1].date()):
        w = w.iloc[:-1]
    return w


def momentum_state(d: pd.DataFrame, allowed=None) -> Optional[dict]:
    """Where the stock stands under the weekly rule as of the last completed week.

    ``allowed(day)`` says whether an entry signalled at that day's close may be
    taken (the monthly momentum list). A skipped entry is not held, so its later
    exit is not reported either.
    """
    w = weekly_bars(d)
    if len(w) < MOM_MIN_WEEKS:
        return None
    r = weekly_rsi(w.close.to_numpy(float))
    holding, entry_week, exit_week, exited_entry = False, None, None, None
    for i in range(1, len(w)):
        if not holding and r[i] > MOM_RSI_IN and r[i - 1] <= MOM_RSI_IN:
            if allowed is not None and not allowed(d.date.iloc[int(w.end.iloc[i])]):
                continue
            holding, entry_week = True, i
        elif holding and r[i] < MOM_RSI_OUT:
            holding, exit_week, exited_entry = False, i, entry_week
    last = len(w) - 1
    end_idx = int(w.end.iloc[last])
    n = len(d)
    week_end = d.date.iloc[end_idx]
    # a week whose last day was a holiday the calendar didn't know is picked up on the next session
    fresh = end_idx == n - 1 or (end_idx == n - 2 and not nse_calendar.is_week_last_session(week_end.date()))
    close = float(d.close.iloc[-1])
    wc = w.close.to_numpy(float)
    hi = float(d.high.iloc[-252:].max())
    out = {"week_ending": week_end.date().isoformat(), "fresh": fresh, "rsi": float(r[last]),
           "rsi_prev": float(r[last - 1]), "close": close, "status": None,
           "week_chg_pct": float((wc[last] / wc[last - 1] - 1) * 100),
           "below_high_pct": float((1 - close / hi) * 100) if hi > 0 else None}
    if holding and entry_week == last:
        out["status"] = "NEW"
    elif not holding and exit_week == last:
        out["status"] = "EXIT"
    elif holding:
        out["status"] = "HOLD"
    else:
        return None
    if out["status"] in ("HOLD", "EXIT"):
        ew = entry_week if out["status"] == "HOLD" else exited_entry
        bar = int(w.end.iloc[ew]) + 1
        if bar < n:
            entry = float(d.open.iloc[bar])
            out.update({"entry_date": d.date.iloc[bar].date().isoformat(), "entry": entry,
                        "gain_pct": (close / entry - 1) * 100, "weeks": last - ew})
    return out


def weekly_momentum(prepared: Dict[str, pd.DataFrame], mom_list: Optional[MomentumList] = None,
                    posted: Optional[Dict[str, Iterable[str]]] = None) -> dict:
    """New buys / exits for the last completed week and stocks still held under the rule.
    A new buy must be on the monthly momentum list at the signal close. An earlier one only counts as held if we
    posted it: ``posted`` maps symbol -> the week-ending dates (ISO) of its posted BUYs."""
    mom_list = mom_list if mom_list is not None else MomentumList(prepared)
    states = {}
    for s, d in prepared.items():
        w = weekly_bars(d)
        if len(w) < MOM_MIN_WEEKS:
            continue
        last, weeks = d.date.iloc[int(w.end.iloc[-1])], set((posted or {}).get(s, ()))
        st = momentum_state(d, allowed=lambda day: day.date().isoformat() in weeks or (day == last and mom_list.has(s, day)))
        if st:
            st["list_rank"] = mom_list.rank(s, d.date.iloc[-1])
            mom = d["mom12"].iloc[-1]
            st["mom12_pct"] = float(mom * 100) if np.isfinite(mom) else None
            states[s] = st
    rows = [{"symbol": s, **st} for s, st in states.items()]
    by = lambda k: [x for x in rows if x["status"] == k]
    new = sorted(by("NEW"), key=lambda x: -(x["mom12_pct"] if x["mom12_pct"] is not None else -1e9))
    hold = sorted(by("HOLD"), key=lambda x: -(x.get("gain_pct") or 0))
    exits = sorted(by("EXIT"), key=lambda x: x["symbol"])
    week = max((x["week_ending"] for x in rows), default=None)
    fresh = any(x["fresh"] for x in rows if x["week_ending"] == week)
    return {"week_ending": week, "fresh": fresh, "new": new, "exits": exits, "holding": hold, "rule": MOM_RULE}
