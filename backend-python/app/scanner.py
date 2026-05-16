"""Unified scanner: detect patterns → enrich with indicator confirmations → store signals."""
import logging
import pandas as pd
import ta
from datetime import date
from typing import List, Dict, Optional

logger = logging.getLogger("scanner")

from .supabase_client import get_supabase_client, get_candles_for_symbol
from .insights_engine.patterns.chart_patterns import scan_patterns, scan_patterns_weekly


def to_weekly(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate daily candles to weekly."""
    df = df.copy()
    df['week'] = df['ts'].dt.to_period('W').apply(lambda p: p.start_time)
    weekly = df.groupby('week').agg({
        'ts': 'last', 'open': 'first', 'high': 'max',
        'low': 'min', 'close': 'last', 'volume': 'sum'
    }).reset_index(drop=True)
    return weekly.sort_values('ts').reset_index(drop=True)


def compute_confirmations(df: pd.DataFrame, signal_type: str, symbol: str = '') -> Dict:
    """Check RSI, EMA alignment, volume, delivery, and trend template."""
    conf = {}

    # RSI
    if len(df) >= 14:
        rsi = ta.momentum.RSIIndicator(df['close'], window=14).rsi().iloc[-1]
        if not pd.isna(rsi):
            conf['rsi'] = round(float(rsi), 1)
            conf['rsi_supportive'] = bool(rsi < 45) if signal_type == 'BUY' else bool(rsi > 55)
            conf['rsi_not_overbought'] = bool(rsi < 75)

    # EMA alignment (price vs 20 EMA)
    if len(df) >= 20:
        ema20 = ta.trend.EMAIndicator(df['close'], window=20).ema_indicator().iloc[-1]
        if not pd.isna(ema20):
            price = float(df['close'].iloc[-1])
            conf['ema20'] = round(float(ema20), 2)
            conf['ema_aligned'] = bool(price > ema20) if signal_type == 'BUY' else bool(price < ema20)

    # Volume: latest vs 20-day avg
    if len(df) >= 20:
        avg_vol = float(df['volume'].iloc[-20:].mean())
        latest_vol = float(df['volume'].iloc[-1])
        if avg_vol > 0:
            ratio = round(latest_vol / avg_vol, 2)
            conf['volume_ratio'] = ratio
            conf['volume_strong'] = bool(ratio > 1.3)

        # Stage-aware volume: is volume declining during consolidation (last 20 days)?
        if len(df) >= 40:
            vol_first_half = float(df['volume'].iloc[-40:-20].mean())
            vol_second_half = float(df['volume'].iloc[-20:].mean())
            if vol_first_half > 0:
                conf['volume_declining'] = bool(vol_second_half < vol_first_half * 0.85)

    # Delivery % from NSE data
    if symbol:
        try:
            from .market_data import get_delivery_pct
            dlv = get_delivery_pct(symbol)
            if dlv:
                conf['delivery_pct'] = dlv['delivery_pct']
                conf['avg_delivery_pct'] = dlv['avg_delivery_pct']
                conf['delivery_strong'] = dlv['delivery_strong']
        except Exception:
            pass

    # Trend template (Minervini SEPA)
    if len(df) >= 200:
        from .momentum import check_trend_template, compute_stage2_weeks
        template = check_trend_template(df)
        conf['trend_template_score'] = template['passed_count']
        conf['trend_template_passes'] = template['passes']
        conf['trend_template_rules'] = template['rules']
        conf['sma50'] = template['sma50']
        conf['sma150'] = template['sma150']
        conf['sma200'] = template['sma200']
        conf['pct_from_high'] = template['pct_from_high']
        conf['pct_from_low'] = template['pct_from_low']
        # Stage 2 streak
        s2 = compute_stage2_weeks(df)
        conf['stage2_weeks'] = s2['weeks']
        conf['stage2_since'] = s2['since']

    # Tightness — count days in last 60 where intraday low stayed within 0.4% of prev close
    # ≥40 days = ★★★ institutional accumulation, ≥30 days = ★★ steady, <30 = nothing shown
    if len(df) >= 61:
        closes = df['close'].values.astype(float)
        lows   = df['low'].values.astype(float)
        tight_days = 0
        for i in range(len(df) - 60, len(df)):
            prev_close = closes[i - 1]
            if prev_close > 0 and (lows[i] - prev_close) / prev_close >= -0.004:
                tight_days += 1
        conf['tight_days'] = tight_days
        conf['tight_stars'] = 3 if tight_days >= 40 else 2 if tight_days >= 30 else 0

    return conf


def compute_confidence(pattern_quality: float, rr: float, confirmations: Dict, status: str = '', has_confluence: bool = False) -> float:
    """Confidence 0-1 based on stage-aware volume, confluence, pattern quality, and trend template.
    
    Weights:
    - Stage-aware volume (30%): breakout needs spike, forming needs declining volume
    - Confluence bonus (25%): pattern + surfer agreeing
    - Pattern quality/tightness (25%): from pattern detector
    - Trend template bonus (15%): Minervini SEPA criteria
    - RSI penalty (5%): overbought = less attractive
    
    R:R used as minimum filter only (reject < 1.5), not as ranking factor.
    """
    score = 0.0

    # 1. Stage-aware volume (30%)
    is_breakout = status in ('BREAKOUT', 'BREAKOUT_WEAK')
    if is_breakout:
        # Breakout: want volume spike
        vol_ratio = confirmations.get('volume_ratio', 1.0)
        score += min(vol_ratio / 2.5, 1.0) * 0.30
    else:
        # Forming/Near breakout: want declining volume (supply drying up)
        if confirmations.get('volume_declining'):
            score += 0.30
        elif confirmations.get('volume_ratio', 1.0) < 1.0:
            score += 0.20  # below average volume is OK
        else:
            score += 0.10  # high volume during consolidation is less ideal

    # 2. Confluence bonus (25%)
    if has_confluence:
        score += 0.25
    
    # 3. Pattern quality (25%)
    score += pattern_quality * 0.25

    # 4. Trend template bonus (15%)
    template_score = confirmations.get('trend_template_score', 0)
    score += min(template_score / 7.0, 1.0) * 0.15

    # 5. RSI penalty (5%): not overbought = +5%
    if confirmations.get('rsi_not_overbought', True):
        score += 0.05

    return round(min(score, 1.0), 3)


_signal_batch: list = []
_signal_history_batch: list = []
_delete_symbols: set = set()


def queue_signal(signal: Dict):
    """Queue signal for batch write instead of individual HTTP call."""
    _signal_batch.append(signal)
    # signal_history is now appended only for actionable signals (see run_scanner_for_symbol)


def queue_delete(symbol: str):
    """Queue symbol for batch signal delete."""
    _delete_symbols.add(symbol)


_SKIP_SUFFIXES = ('ETF', 'BEES', 'IETF', 'BETF', 'CASE', 'BETA')
_SKIP_CONTAINS = ('LIQUID', 'GOLDETF', 'SILVRETF', 'SILVETF', 'NIFTY', 'SENSEX', 'BBETF', 'BSLSEN')
_SKIP_PREFIXES = ('NIFTY', 'NIF100', 'NIF50', 'NEXT50', 'NEXT30')
# Explicit ETF symbols that don't match suffix/contains patterns
_SKIP_EXACT = frozenset({
    'AONEGOLD', 'AXISGOLD', 'BBNPPGOLD', 'BBNPNBETF', 'CHOICEGOLD',
    'EGOLD', 'ESILVER', 'GOLD1', 'GOLD360', 'SILVER', 'SILVER1', 'SILVER360',
    'TATAGOLD', 'TATSILV', 'UNIONGOLD', 'IVZINGOLD', 'LICMFGOLD',
    'MOGOLD', 'MOSILVER', 'TWCGOLDETF', 'GROWWGOLD', 'GROWWSLVR',
    'SBIETFPB', 'SBILIQETF', 'SBISILVER', 'ELIQUID', 'ELM250',
})


def _is_etf_or_index(symbol: str) -> bool:
    s = symbol.upper()
    return (s in _SKIP_EXACT or
            any(s.endswith(x) for x in _SKIP_SUFFIXES) or
            any(x in s for x in _SKIP_CONTAINS) or
            any(s.startswith(x) for x in _SKIP_PREFIXES))


# Batch collector — accumulated during scan, flushed once at end
_sr_batch: list = []


def flush_batches():
    """Batch upsert all collected signals, S/R levels, and signal history."""
    sb = get_supabase_client()

    # Delete old signals for all scanned symbols (one batch per 50 symbols)
    if _delete_symbols:
        syms = list(_delete_symbols)
        for i in range(0, len(syms), 50):
            sb.table('signals').delete().in_('symbol', syms[i:i+50]).execute()
        logger.info("Deleted old signals for %d symbols", len(syms))
        _delete_symbols.clear()

    # Batch upsert signals — normalize keys so all rows match
    if _signal_batch:
        all_keys = set()
        for s in _signal_batch:
            all_keys.update(s.keys())
        normalized = [{k: s.get(k) for k in all_keys} for s in _signal_batch]
        for i in range(0, len(normalized), 500):
            sb.table('signals').upsert(normalized[i:i+500], on_conflict='symbol,pattern,detected_on').execute()
        logger.info("Flushed %d signals", len(_signal_batch))
        _signal_batch.clear()

    # Batch upsert signal history → R2
    if _signal_history_batch:
        from .signal_store import add_signals
        add_signals(_signal_history_batch)
        logger.info("Flushed %d signal history entries to R2", len(_signal_history_batch))
        _signal_history_batch.clear()

    # Batch upsert S/R
    if _sr_batch:
        for i in range(0, len(_sr_batch), 500):
            sb.table('market_cache').upsert(_sr_batch[i:i+500], on_conflict='sector').execute()
        logger.info("Flushed %d S/R levels", len(_sr_batch))
        _sr_batch.clear()


async def run_scanner_for_symbol(symbol: str, target_date: Optional[str] = None,
                                local_csv: Optional[str] = None,
                                adjusted_df: Optional[pd.DataFrame] = None):
    """Detect patterns, enrich with confirmations, store as signals.
    
    Priority: adjusted_df (from ingest, already split-adjusted) > local_csv > Supabase.
    """
    if _is_etf_or_index(symbol):
        return

    if adjusted_df is not None:
        df = adjusted_df.copy()
        df.columns = [c.strip().lower() for c in df.columns]
        df['ts'] = pd.to_datetime(df['date'])
        for col in ('open', 'high', 'low', 'close', 'volume'):
            df[col] = pd.to_numeric(df[col], errors='coerce')
        df = df.dropna(subset=['ts', 'close']).sort_values('ts').reset_index(drop=True)
        if len(df) > 500:
            df = df.iloc[-500:]
    elif local_csv:
        try:
            df = pd.read_csv(local_csv)
            df.columns = [c.strip().lower() for c in df.columns]
            df['ts'] = pd.to_datetime(df['date'])
            for col in ('open', 'high', 'low', 'close', 'volume'):
                df[col] = pd.to_numeric(df[col], errors='coerce')
            df = df.dropna(subset=['ts', 'close']).sort_values('ts').reset_index(drop=True)
            if len(df) > 500:
                df = df.iloc[-500:]
        except Exception:
            return
    else:
        candles = get_candles_for_symbol(symbol, days=500)
        if not candles:
            return
        df = pd.DataFrame(candles)
        df['ts'] = pd.to_datetime(df['ts'])
        df = df.sort_values('ts').reset_index(drop=True)

    # Use latest candle date as detected_on (not today — data might be stale)
    if not target_date:
        target_date = str(df['ts'].iloc[-1].date())

    if len(df) < 20:
        return

    # Compute support/resistance levels (batched — written at end)
    try:
        from .support_resistance import detect_sr_levels
        sr_levels = detect_sr_levels(df)
        if sr_levels:
            _sr_batch.append({'sector': f'_sr_{symbol}', 'data': sr_levels})
    except Exception:
        pass

    # Step 1: Detect patterns on daily (short-term: flags, VCP, triangles)
    patterns = scan_patterns(df, symbol)

    # Step 2: Detect patterns on weekly (long-term: cup & handle, H&S, double top/bottom)
    daily_pattern_names = {p['pattern'] for p in patterns}
    if len(df) >= 60:
        wdf = to_weekly(df)
        if len(wdf) >= 15:
            weekly_patterns = scan_patterns_weekly(wdf, symbol)
            # Skip weekly duplicates of daily patterns
            weekly_patterns = [p for p in weekly_patterns if p['pattern'] not in daily_pattern_names]
            # Tag weekly patterns
            for p in weekly_patterns:
                p['pattern'] = f"{p['pattern']} (W)"
            patterns.extend(weekly_patterns)

    # Step 2: 52W breakout detection
    from .momentum import detect_52w_breakout
    breakout = detect_52w_breakout(df, symbol)
    if breakout:
        patterns.append(breakout)

    # Step 3: Detect surfer stocks (EMA riding)
    from .surfer import detect_surfers
    surfers = detect_surfers(df, symbol)
    for s in surfers:
        # Only store actionable surfers (ENTRY, NEAR_EMA, EXIT)
        if s['status'] in ('ENTRY', 'NEAR_EMA', 'EXIT', 'SURFING'):
            mbp = s.get('median_bounce_pct', 10.0)
            ema_val = s['ema_value']
            current = s['price']

            if s['status'] == 'EXIT':
                # Short entry: price broke below EMA
                entry_price = current
                sl_price = round(ema_val * 1.02, 2)          # SL 2% above EMA
                risk = (sl_price - entry_price) / entry_price
                target_pct = max(mbp / 100, risk * 2)
                target_price = round(entry_price * (1 - target_pct), 2)
            else:
                # Long entry: use EMA value as entry (trader enters at EMA on pullback)
                # This is the correct way to backtest EMA surfer — entry AT the EMA
                entry_price = ema_val
                sl_price = round(ema_val * 0.98, 2)           # SL 2% below EMA
                risk = (entry_price - sl_price) / entry_price  # = 2%
                target_pct = max(mbp / 100, risk * 2)          # min 2:1 R:R
                target_price = round(entry_price * (1 + target_pct), 2)

            risk_reward = round(target_pct / risk, 1) if risk > 0 else 0
            patterns.append({
                'pattern': f"Surfer {s['ema']}",
                'signal_type': 'SELL' if s['status'] == 'EXIT' else 'BUY',
                'buy_price': entry_price,
                'stop_loss': sl_price,
                'target_price': target_price,
                'risk_reward': risk_reward,
                'extra': {
                    'status': s['status'],
                    'ema_period': s['ema_period'],
                    'ema_value': s['ema_value'],
                    'bounces': s['bounces'],
                    'median_bounce_pct': mbp,
                    'distance_to_trendline_pct': s['distance_pct'],
                    'above_pct': s['above_pct'],
                    'days_above_ema': s.get('days_above_ema', 0),
                    'ema_slope': s['ema_slope'],
                    'weeks_above_ema': s.get('weeks_above_ema', 0),
                    'exit_confirm_days': s.get('exit_confirm_days', 2),
                    'quality': min(s['bounces'] / 6, 1.0),
                },
            })

    # Queue delete of old signals for this stock (batched at end)
    queue_delete(symbol)

    if not patterns:
        return

    # Step 2: Compute indicator confirmations once (same for all patterns of same direction)
    buy_conf = compute_confirmations(df, 'BUY', symbol)
    sell_conf = compute_confirmations(df, 'SELL', symbol)

    # Detect confluence: has both pattern and surfer signals?
    has_pattern = any(not p.get('pattern', '').startswith('Surfer') for p in patterns)
    has_surfer = any(p.get('pattern', '').startswith('Surfer') for p in patterns)
    has_confluence = has_pattern and has_surfer

    # Detect conflicting directions (BUY + SELL on same stock)
    has_buy = any(p['signal_type'] == 'BUY' for p in patterns)
    has_sell = any(p['signal_type'] == 'SELL' for p in patterns)
    has_conflict = has_buy and has_sell

    # Step 3: Enrich each pattern and store
    count = 0
    for pat in patterns:
        conf = buy_conf if pat['signal_type'] == 'BUY' else sell_conf
        quality = pat.get('extra', {}).get('quality', 0.5)
        rr = pat.get('risk_reward', 0)
        status = pat.get('extra', {}).get('status', '')
        is_buy = pat['signal_type'] == 'BUY'

        # ── Hard quality filters (Minervini / IBD criteria) ──────────────────
        # Only applied to actionable BUY signals (BREAKOUT, ENTRY)
        # SELL/EXIT signals are not filtered — they're risk management
        if is_buy and status in ('BREAKOUT', '52W_BREAKOUT', 'ENTRY'):

            # 1. Stage 2 filter: stock must be above rising 200 SMA with 50 SMA > 200 SMA
            #    Minervini: "Never buy a stock that is not in Stage 2"
            rules = conf.get('trend_template_rules', {})
            stage2 = (
                rules.get('1_above_150_200') and   # price above 150 + 200 SMA
                rules.get('3_200_trending_up') and  # 200 SMA rising
                rules.get('4_50_above_150_200')     # 50 SMA > 150 + 200 SMA
            )
            if not stage2:
                continue  # skip — not in Stage 2

            # 2. Volume confirmation: breakout must have >1.5x average volume
            #    Only enforce on breakout signals, not EMA retests (surfer ENTRY)
            if status in ('BREAKOUT', '52W_BREAKOUT'):
                vol_ratio = conf.get('volume_ratio', 0)
                if vol_ratio < 1.5:
                    continue  # skip — no volume confirmation

            # 3. Relative strength filter: stock must be outperforming Nifty
            #    RS > 0 means stock gained more (or lost less) than Nifty
            rs = conf.get('rs') if conf.get('rs') is not None else conf.get('trend_template_rules', {}).get('rs')
            # RS is stored in confirmations as part of trend template
            # Fall back to checking sma50 vs price as proxy if RS not available
            sma50 = conf.get('sma50')
            price = float(df['close'].iloc[-1]) if len(df) else 0
            above_50 = price > sma50 if sma50 else True  # if no data, don't filter
            if not above_50:
                continue  # skip — below 50 SMA, not showing relative strength
        # ─────────────────────────────────────────────────────────────────────

        confidence = compute_confidence(quality, rr, conf, status=status, has_confluence=has_confluence)

        # Penalize conflicting signals — BUY + SELL on same stock means unclear direction
        if has_conflict:
            confidence = round(confidence * 0.6, 3)

        signal = {
            'symbol': symbol,
            'pattern': pat['pattern'],
            'signal_type': pat['signal_type'],
            'detected_on': target_date,
            'confidence': confidence,
            'buy_price': pat.get('buy_price'),
            'stop_loss': pat.get('stop_loss'),
            'target_price': pat.get('target_price'),
            'risk_reward': rr,
            'confirmations': {**conf, **{k: v for k, v in pat.get('extra', {}).items() if k in ('pivot', 'r1', 'r2') and v is not None}},
            'drawing': pat.get('drawing') if pat.get('drawing', {}).get('type') == 'harmonic' else {
                'points': pat.get('extra', {}).get('drawing_points'),
                'breakout_line': pat.get('extra', {}).get('breakout_line'),
                'breakout_date': pat.get('extra', {}).get('breakout_date'),
                'status': pat.get('extra', {}).get('status'),
                'distance_pct': pat.get('extra', {}).get('distance_to_trendline_pct'),
                'ema_period': pat.get('extra', {}).get('ema_period'),
                'days_above_ema': pat.get('extra', {}).get('days_above_ema'),
                'weeks_above_ema': pat.get('extra', {}).get('weeks_above_ema'),
                'exit_confirm_days': pat.get('extra', {}).get('exit_confirm_days'),
            },
        }

        queue_signal(signal)
        count += 1

        # Also queue to signal_history only if actionable (confirmed breakout/entry)
        status = pat.get('extra', {}).get('status', '')
        ACTIONABLE = ('BREAKOUT', '52W_BREAKOUT', 'ENTRY', 'EXIT', 'BREAKDOWN')
        if status in ACTIONABLE:
            _signal_history_batch.append({
                'symbol': signal['symbol'], 'pattern': signal['pattern'],
                'signal_type': signal['signal_type'], 'detected_on': signal['detected_on'],
                'confidence': signal.get('confidence'), 'buy_price': signal.get('buy_price'),
                'stop_loss': signal.get('stop_loss'), 'target_price': signal.get('target_price'),
                'risk_reward': signal.get('risk_reward'),
                'status': status,
            })

    if count:
        print(f"  {symbol}: {count} signals queued")


def scan_symbol_pure(symbol: str, adjusted_df: pd.DataFrame) -> Optional[Dict]:
    """Pure-function scanner: returns results dict instead of mutating globals.
    Safe for use with ProcessPoolExecutor.
    """
    if _is_etf_or_index(symbol):
        return None

    df = adjusted_df.copy()
    df.columns = [c.strip().lower() for c in df.columns]
    df['ts'] = pd.to_datetime(df['date'])
    for col in ('open', 'high', 'low', 'close', 'volume'):
        df[col] = pd.to_numeric(df[col], errors='coerce')
    df = df.dropna(subset=['ts', 'close']).sort_values('ts').reset_index(drop=True)
    if len(df) > 500:
        df = df.iloc[-500:]
    if len(df) < 20:
        return None

    target_date = str(df['ts'].iloc[-1].date())

    # S/R levels
    sr = None
    try:
        from .support_resistance import detect_sr_levels
        sr_levels = detect_sr_levels(df)
        if sr_levels:
            sr = {'sector': f'_sr_{symbol}', 'data': sr_levels}
    except Exception:
        pass

    # Patterns (daily + weekly + 52W breakout + surfer)
    patterns = scan_patterns(df, symbol)

    daily_pattern_names = {p['pattern'] for p in patterns}
    if len(df) >= 60:
        wdf = to_weekly(df)
        if len(wdf) >= 15:
            weekly_patterns = scan_patterns_weekly(wdf, symbol)
            weekly_patterns = [p for p in weekly_patterns if p['pattern'] not in daily_pattern_names]
            for p in weekly_patterns:
                p['pattern'] = f"{p['pattern']} (W)"
            patterns.extend(weekly_patterns)

    from .momentum import detect_52w_breakout
    breakout = detect_52w_breakout(df, symbol)
    if breakout:
        patterns.append(breakout)

    from .surfer import detect_surfers
    for s in detect_surfers(df, symbol):
        if s['status'] in ('ENTRY', 'NEAR_EMA', 'EXIT', 'SURFING'):
            mbp = s.get('median_bounce_pct', 10.0)
            ema_val = s['ema_value']
            current = s['price']

            if s['status'] == 'EXIT':
                entry_price = current
                sl_price = round(ema_val * 1.02, 2)
                risk = (sl_price - entry_price) / entry_price
                target_pct = max(mbp / 100, risk * 2)
                target_price = round(entry_price * (1 - target_pct), 2)
            else:
                entry_price = ema_val
                sl_price = round(ema_val * 0.98, 2)
                risk = (entry_price - sl_price) / entry_price
                target_pct = max(mbp / 100, risk * 2)
                target_price = round(entry_price * (1 + target_pct), 2)

            risk_reward = round(target_pct / risk, 1) if risk > 0 else 0
            patterns.append({
                'pattern': f"Surfer {s['ema']}",
                'signal_type': 'SELL' if s['status'] == 'EXIT' else 'BUY',
                'buy_price': entry_price,
                'stop_loss': sl_price,
                'target_price': target_price,
                'risk_reward': risk_reward,
                'extra': {
                    'status': s['status'], 'ema_period': s['ema_period'],
                    'ema_value': s['ema_value'], 'bounces': s['bounces'],
                    'median_bounce_pct': mbp,
                    'distance_to_trendline_pct': s['distance_pct'],
                    'above_pct': s['above_pct'], 'days_above_ema': s.get('days_above_ema', 0), 'ema_slope': s['ema_slope'],
                    'weeks_above_ema': s.get('weeks_above_ema', 0),
                    'exit_confirm_days': s.get('exit_confirm_days', 2),
                    'quality': min(s['bounces'] / 6, 1.0),
                },
            })

    if not patterns:
        return {'symbol': symbol, 'signals': [], 'sr': sr}

    buy_conf = compute_confirmations(df, 'BUY', symbol)
    sell_conf = compute_confirmations(df, 'SELL', symbol)

    has_pattern = any(not p.get('pattern', '').startswith('Surfer') for p in patterns)
    has_surfer = any(p.get('pattern', '').startswith('Surfer') for p in patterns)
    has_confluence = has_pattern and has_surfer
    has_buy = any(p['signal_type'] == 'BUY' for p in patterns)
    has_sell = any(p['signal_type'] == 'SELL' for p in patterns)
    has_conflict = has_buy and has_sell

    signals = []
    for pat in patterns:
        conf = buy_conf if pat['signal_type'] == 'BUY' else sell_conf
        quality = pat.get('extra', {}).get('quality', 0.5)
        rr = pat.get('risk_reward', 0)
        status = pat.get('extra', {}).get('status', '')
        confidence = compute_confidence(quality, rr, conf, status=status, has_confluence=has_confluence)
        if has_conflict:
            confidence = round(confidence * 0.6, 3)

        signals.append({
            'symbol': symbol, 'pattern': pat['pattern'],
            'signal_type': pat['signal_type'], 'detected_on': target_date,
            'confidence': confidence,
            'buy_price': pat.get('buy_price'), 'stop_loss': pat.get('stop_loss'),
            'target_price': pat.get('target_price'), 'risk_reward': rr,
            'confirmations': conf,
            'drawing': pat.get('drawing') if pat.get('drawing', {}).get('type') == 'harmonic' else {
                'points': pat.get('extra', {}).get('drawing_points'),
                'breakout_line': pat.get('extra', {}).get('breakout_line'),
                'breakout_date': pat.get('extra', {}).get('breakout_date'),
                'status': pat.get('extra', {}).get('status'),
                'distance_pct': pat.get('extra', {}).get('distance_to_trendline_pct'),
                'ema_period': pat.get('extra', {}).get('ema_period'),
                'days_above_ema': pat.get('extra', {}).get('days_above_ema'),
                'weeks_above_ema': pat.get('extra', {}).get('weeks_above_ema'),
                'exit_confirm_days': pat.get('extra', {}).get('exit_confirm_days'),
            },
        })

    # ML scoring — score the stock once, attach probability to each signal
    # Model predicts P(price hits +8% before -3% in 30 days) — trained on bullish patterns
    # BUY signals:  show if ml_prob >= THRESHOLD (model confident stock goes up)
    # SELL signals: show if ml_prob <= 0.35 (model says stock unlikely to go up = bearish)
    # Price Action: if ml_prob >= 0.85 and no actionable patterns, generate a pure PA signal
    ml_prob = None
    try:
        from .ml_scorer import score_signal, THRESHOLD as ML_THRESHOLD, PA_THRESHOLD
        ml_prob = score_signal(df)
    except Exception:
        PA_THRESHOLD = 0.80
        pass

    actionable = [s for s in signals if s.get('drawing', {}).get('status') in
                  ('BREAKOUT', '52W_BREAKOUT', 'ENTRY', 'EXIT', 'BREAKDOWN')]

    if ml_prob is not None:
        for s in signals:
            s['ml_score'] = round(ml_prob, 3)
        actionable = [s for s in actionable if
                      (s['signal_type'] == 'BUY'  and ml_prob >= ML_THRESHOLD) or
                      (s['signal_type'] == 'SELL' and ml_prob <= 0.35)]

        # Price Action signal — high ML score but no pattern-based actionable signal
        has_buy_actionable = any(s['signal_type'] == 'BUY' for s in actionable)
        if ml_prob >= PA_THRESHOLD and not has_buy_actionable:
            entry = float(df['close'].iloc[-1])
            sl    = float(df['low'].iloc[-10:].min())
            risk  = entry - sl
            if risk > 0:
                target = round(entry + risk * 2, 2)
                pa_signal = {
                    'symbol': symbol,
                    'pattern': 'Price Action',
                    'signal_type': 'BUY',
                    'detected_on': target_date,
                    'confidence': round(ml_prob, 3),
                    'ml_score': round(ml_prob, 3),
                    'buy_price': round(entry, 2),
                    'stop_loss': round(sl, 2),
                    'target_price': target,
                    'risk_reward': 2.0,
                    'confirmations': buy_conf,
                    'drawing': {'status': 'ENTRY'},
                }
                signals.append(pa_signal)
                actionable.append(pa_signal)

    return {'symbol': symbol, 'signals': signals, 'sr': sr, 'actionable_signals': actionable}
