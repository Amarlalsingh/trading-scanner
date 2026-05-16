"""Surfer stocks: stocks riding above key EMAs.

Standard surfing criteria:
- Price consistently above EMA (65%+ of last 60 candles)
- EMA slope is positive (rising trend)
- 3+ bounces off EMA (wick/close touches EMA zone then recovers)
- Entry: price retests EMA and next candle confirms bounce
- Exit: 2 consecutive closes below EMA + lower high
"""
import pandas as pd
from typing import List, Dict
from .strategy_params import get_params

EMA_CONFIGS = [
    (10, '10 EMA', 'momentum'),
    (20, '20 EMA', 'swing'),
    (50, '50 EMA', 'positional'),
]


def detect_surfers(df: pd.DataFrame, symbol: str) -> List[Dict]:
    if len(df) < 70:
        return []

    # Load optimized params (falls back to defaults if optimizer hasn't run yet)
    p = get_params('surfer')
    active_periods = set(p.get('ema_periods', [10, 20, 50]))
    min_above_pct  = p.get('min_above_pct', 80)
    min_bounces    = p.get('min_bounces', 3)
    entry_prox     = p.get('entry_proximity', 0.0125)
    support_tol    = p.get('support_tolerance', entry_prox)
    max_crossings  = p.get('max_crossings_below', 1)
    max_consec_ok  = p.get('max_consecutive_below', 3)
    exit_days      = max(1, int(p.get('exit_confirm_days', 2)))

    close = df['close']
    high = df['high']
    low = df['low']

    def _consecutive_days_above_active_ema(close_s: pd.Series, ema_s: pd.Series) -> int:
        consec_days = 0
        for i in range(len(close_s) - 1, -1, -1):
            if float(close_s.iloc[i]) > float(ema_s.iloc[i]):
                consec_days += 1
            else:
                break
        return consec_days

    def _weeks_above_active_ema(close_s: pd.Series, ema_s: pd.Series) -> int:
        consec_days = _consecutive_days_above_active_ema(close_s, ema_s)
        if consec_days <= 0:
            return 0
        return max(1, consec_days // 5)

    found_ema = None
    for ema_period, label, style in EMA_CONFIGS:
        if ema_period not in active_periods:
            continue
        
        ema = df['close'].ewm(span=ema_period, adjust=False).mean()
        
        if ema.isna().iloc[-1]:
            continue

        ema_val = float(ema.iloc[-1])
        current = float(close.iloc[-1])
        lookback = min(60, len(df))
        recent = df.iloc[-lookback:]
        recent_ema = ema.iloc[-lookback:]

        # 1. EMA must be rising
        ema_20_ago = float(ema.iloc[-min(20, len(df))])
        if ema_val <= ema_20_ago:
            continue

        # 2. Price above EMA for min_above_pct% of lookback
        above_mask = recent['close'] > recent_ema
        above_count = int(above_mask.sum())
        above_pct = above_count / lookback * 100
        if above_pct < min_above_pct:
            continue

        # 3. Max consecutive candles below EMA in lookback: reject if 5+ in a row
        max_consec_below = 0
        consec = 0
        for v in above_mask:
            if not v:
                consec += 1
                max_consec_below = max(max_consec_below, consec)
            else:
                consec = 0
        if max_consec_below > max_consec_ok:
            continue

        # 4. Sustained break check: within last 3x EMA period, reject if stock was below
        #    EMA for >= EMA period consecutive days (major breakdown, not a surfer)
        if ema_period >= 50:
            check_window = min(ema_period * 3, len(df))
            window_above = close.iloc[-check_window:] > ema.iloc[-check_window:]
            max_consec = 0; c = 0
            for v in window_above:
                if not v: c += 1; max_consec = max(max_consec, c)
                else: c = 0
            if max_consec >= ema_period:
                continue

        # 5. Max crossings below EMA
        crossings_below = 0
        for i in range(1, lookback):
            prev_above = float(recent['close'].iloc[i-1]) > float(recent_ema.iloc[i-1])
            curr_below = float(recent['close'].iloc[i]) < float(recent_ema.iloc[i])
            if prev_above and curr_below:
                crossings_below += 1
        if crossings_below > max_crossings:
            continue

        # 5. Count bounces and track bounce heights for target calculation
        bounces = 0
        bounce_pcts = []
        in_bounce = False
        bounce_low_ema = 0.0
        bounce_high = 0.0
        for i in range(1, lookback - 1):
            lo = float(recent['low'].iloc[i])
            c = float(recent['close'].iloc[i])
            hi = float(recent['high'].iloc[i])
            e = float(recent_ema.iloc[i])
            if e > 0 and lo <= e * (1 + support_tol) and c > e:
                next_c = float(recent['close'].iloc[i + 1])
                if next_c > c:
                    bounces += 1
                    in_bounce = True
                    bounce_low_ema = e
                    bounce_high = hi
            elif in_bounce and c > e:
                bounce_high = max(bounce_high, hi)
            elif in_bounce and c < e:
                # Bounce ended
                if bounce_low_ema > 0:
                    pct = (bounce_high - bounce_low_ema) / bounce_low_ema * 100
                    if pct > 1:
                        bounce_pcts.append(round(pct, 1))
                in_bounce = False
        # Close last open bounce
        if in_bounce and bounce_low_ema > 0:
            bounce_high = max(bounce_high, float(recent['high'].iloc[-1]))
            pct = (bounce_high - bounce_low_ema) / bounce_low_ema * 100
            if pct > 1:
                bounce_pcts.append(round(pct, 1))

        if bounces < min_bounces:
            continue

        # Target from median bounce height
        median_bounce_pct = sorted(bounce_pcts)[len(bounce_pcts) // 2] if bounce_pcts else 10.0

        # Entry/Exit/Status
        c_prev = float(close.iloc[-2])
        lo_prev = float(low.iloc[-2])
        h_prev = float(high.iloc[-2])
        e_prev = float(ema.iloc[-2])
        entry_signal = (e_prev > 0 and lo_prev <= e_prev * (1 + entry_prox)
                       and c_prev > e_prev and current > h_prev)

        near_ema = abs(current - ema_val) / ema_val < entry_prox and current > ema_val

        exit_signal = False
        if len(df) >= exit_days:
            recent_closes = close.iloc[-exit_days:]
            recent_exit_ema = ema.iloc[-exit_days:]
            exit_signal = bool((recent_closes < recent_exit_ema).all())

        if exit_signal:
            status = 'EXIT'
        elif entry_signal:
            status = 'ENTRY'
        elif near_ema:
            status = 'NEAR_EMA'
        elif current > ema_val:
            status = 'SURFING'
        else:
            status = 'CAUTION'

        days_above_ema = _consecutive_days_above_active_ema(close, ema)
        found_ema = {
            'symbol': symbol,
            'ema': label,
            'style': style,
            'ema_period': ema_period,
            'ema_value': round(ema_val, 2),
            'price': round(current, 2),
            'distance_pct': round((current - ema_val) / ema_val * 100, 1),
            'above_pct': round(above_pct, 0),
            'bounces': bounces,
            'bounce_pcts': bounce_pcts,
            'median_bounce_pct': median_bounce_pct,
            'ema_slope': round((ema_val - ema_20_ago) / ema_20_ago * 100, 1),
            'days_above_ema': days_above_ema,
            'weeks_above_ema': max(1, days_above_ema // 5) if days_above_ema > 0 else 0,
            'status': status,
            'exit_confirm_days': exit_days,
        }
        break  # Only report tightest EMA being surfed

    return [found_ema] if found_ema else []
