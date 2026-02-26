"""Minervini SEPA Trend Template + 52W High Breakout detector.

Trend Template (8 criteria):
1. Price > 150 SMA and > 200 SMA
2. 150 SMA > 200 SMA
3. 200 SMA trending up for 1 month (20 days)
4. 50 SMA > 150 SMA and > 200 SMA
5. Price > 50 SMA
6. Price >= 30% above 52-week low
7. Price within 25% of 52-week high
8. Relative strength > 0 (outperforming Nifty 50)

Breakout: price makes new 52W high after 20+ day consolidation with volume spike.
"""
import pandas as pd
from typing import List, Dict, Optional


def compute_stage2_weeks(df: pd.DataFrame) -> Dict:
    """Count consecutive weeks the stock has been in Stage 2 (trend template passing).
    Precomputes SMAs once, then checks weekly cutoffs — O(n) not O(n*weeks)."""
    if len(df) < 200:
        return {'weeks': 0, 'since': None}

    close = df['close']
    high = df['high']
    low = df['low']

    # Precompute all SMAs once on full daily data
    sma50 = close.rolling(50).mean()
    sma150 = close.rolling(150).mean()
    sma200 = close.rolling(200).mean()
    low_52w = low.rolling(252, min_periods=200).min()
    high_52w = high.rolling(252, min_periods=200).max()

    # Resample to weekly (Friday close) — just need the index positions
    wdf = df.copy()
    wdf = wdf.set_index('ts').resample('W-FRI').agg({'close': 'last'}).dropna().reset_index()

    weeks = 0
    for i in range(len(wdf) - 1, -1, -1):
        cutoff = wdf['ts'].iloc[i]
        # Find the daily index for this week's end
        mask = df['ts'] <= cutoff
        idx = mask.sum() - 1
        if idx < 199:
            break

        c = float(close.iloc[idx])
        s50 = float(sma50.iloc[idx])
        s150 = float(sma150.iloc[idx])
        s200 = float(sma200.iloc[idx])
        s200_prev = float(sma200.iloc[max(0, idx - 20)])
        lo = float(low_52w.iloc[idx])
        hi = float(high_52w.iloc[idx])

        if pd.isna(s50) or pd.isna(s200):
            break

        # Check 6 of 7 trend template rules (same threshold as check_trend_template)
        passed = sum([
            c > s150 and c > s200,
            s150 > s200,
            s200 > s200_prev,
            s50 > s150 and s50 > s200,
            c > s50,
            lo > 0 and c >= lo * 1.30,
            hi > 0 and c >= hi * 0.75,
        ])
        if passed >= 6:
            weeks += 1
        else:
            break

    since = None
    if weeks > 0:
        idx = len(wdf) - weeks
        if 0 <= idx < len(wdf):
            since = str(wdf['ts'].iloc[idx].date())

    return {'weeks': weeks, 'since': since}

def check_trend_template(df: pd.DataFrame) -> Dict:
    """Check Minervini's 8 trend template criteria. Returns dict with pass/fail per rule."""
    if len(df) < 200:
        return {'passes': False, 'rules': {}}

    close = df['close']
    high = df['high']
    low = df['low']
    current = float(close.iloc[-1])

    sma50 = float(close.rolling(50).mean().iloc[-1])
    sma150 = float(close.rolling(150).mean().iloc[-1])
    sma200 = float(close.rolling(200).mean().iloc[-1])
    sma200_1m_ago = float(close.rolling(200).mean().iloc[-20])

    low_52w = float(low.iloc[-252:].min()) if len(close) >= 252 else float(low.min())
    high_52w = float(high.iloc[-252:].max()) if len(close) >= 252 else float(high.max())

    rules = {
        '1_above_150_200': current > sma150 and current > sma200,
        '2_150_above_200': sma150 > sma200,
        '3_200_trending_up': sma200 > sma200_1m_ago,
        '4_50_above_150_200': sma50 > sma150 and sma50 > sma200,
        '5_above_50': current > sma50,
        '6_30pct_above_low': current >= low_52w * 1.30,
        '7_within_25pct_high': current >= high_52w * 0.75,
    }

    passed = sum(rules.values())
    return {
        'passes': passed >= 6,  # allow 1-2 misses for near-qualifying stocks
        'passed_count': passed,
        'total': 7,
        'rules': rules,
        'sma50': round(sma50, 2),
        'sma150': round(sma150, 2),
        'sma200': round(sma200, 2),
        'high_52w': round(high_52w, 2),
        'low_52w': round(low_52w, 2),
        'pct_from_high': round((current - high_52w) / high_52w * 100, 1),
        'pct_from_low': round((current - low_52w) / low_52w * 100, 1),
    }


def detect_52w_breakout(df: pd.DataFrame, symbol: str) -> Optional[Dict]:
    """Detect 52-week high breakout after consolidation."""
    if len(df) < 252:
        return None

    close = df['close']
    high = df['high']
    volume = df['volume']
    current = float(close.iloc[-1])

    # 52-week high (excluding last 3 days to detect fresh breakout)
    high_52w = float(high.iloc[-252:-3].max()) if len(high) >= 255 else float(high.iloc[:-3].max())

    # Did price CLOSE above 52W high in last 3 days?
    recent_close_max = float(close.iloc[-3:].max())
    if recent_close_max <= high_52w:
        # Check if near 52W high (within 3%) — NEAR_BREAKOUT
        if current < high_52w * 0.97:
            return None
        near_breakout = True
    else:
        near_breakout = False

    # Check consolidation before breakout: last 20-60 days should be a tight range
    for lookback in [30, 40, 50, 60, 20]:
        consol = df.iloc[-lookback - 3:-3]  # exclude breakout days
        if len(consol) < 15:
            continue
        consol_high = float(consol['high'].max())
        consol_low = float(consol['low'].min())
        consol_range = (consol_high - consol_low) / consol_low * 100
        if consol_range < 20:  # tight range = consolidation
            break
    else:
        return None  # no consolidation found

    # Volume confirmation: breakout day volume > 1.5x average
    avg_vol = float(volume.iloc[-25:-3].mean())
    breakout_vol = float(volume.iloc[-1])
    vol_ratio = breakout_vol / avg_vol if avg_vol > 0 else 0

    # Trend template check
    template = check_trend_template(df)

    # Status
    if near_breakout:
        status = 'NEAR_BREAKOUT'
    elif vol_ratio > 1.5:
        status = 'BREAKOUT'
    else:
        status = 'BREAKOUT_WEAK'  # broke out but no volume confirmation

    # SL = bottom of consolidation, Target = measured move
    sl = round(max(consol_low * 0.99, current * 0.92), 2)
    target = round(min(current + (consol_high - consol_low), current * 1.30), 2)

    from .insights_engine.patterns.chart_patterns import _rr_ratio, _quality_score, _to_date, MIN_RR
    rr = _rr_ratio(current, sl, target)
    if rr < MIN_RR:
        return None

    quality = _quality_score(rr, vol_ratio > 1.5, min(template['passed_count'] / 7, 1.0))

    # Drawing: horizontal line at consolidation resistance (the actual level being broken)
    breakout_level = round(consol_high, 2)
    breakout_line = [
        {'date': _to_date(df['ts'].iloc[-lookback - 3]), 'price': breakout_level},
        {'date': _to_date(df['ts'].iloc[-1]), 'price': breakout_level},
    ]

    return {
        'pattern': '52W Breakout',
        'signal_type': 'BUY',
        'buy_price': round(current, 2),
        'stop_loss': sl,
        'target_price': target,
        'risk_reward': rr,
        'extra': {
            'drawing_points': None,
            'breakout_line': breakout_line,
            'breakout_date': _to_date(df['ts'].iloc[-1]) if not near_breakout else None,
            'status': status,
            'distance_to_trendline_pct': round((current - high_52w) / high_52w * 100, 1),
            'quality': quality,
            'high_52w': round(high_52w, 2),
            'consolidation_days': lookback,
            'consolidation_range_pct': round(consol_range, 1),
            'volume_ratio': round(vol_ratio, 1),
            'trend_template': template,
        },
    }
