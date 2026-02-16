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
    """Check RSI, EMA alignment, volume, and delivery for a given signal direction."""
    conf = {}

    # RSI
    if len(df) >= 14:
        rsi = ta.momentum.RSIIndicator(df['close'], window=14).rsi().iloc[-1]
        if not pd.isna(rsi):
            conf['rsi'] = round(float(rsi), 1)
            conf['rsi_supportive'] = bool(rsi < 45) if signal_type == 'BUY' else bool(rsi > 55)

    # EMA alignment (price vs 20 EMA)
    if len(df) >= 20:
        ema20 = ta.trend.EMAIndicator(df['close'], window=20).ema_indicator().iloc[-1]
        if not pd.isna(ema20):
            price = float(df['close'].iloc[-1])
            conf['ema20'] = round(float(ema20), 2)
            conf['ema_aligned'] = bool(price > ema20) if signal_type == 'BUY' else bool(price < ema20)

    # Volume confirmation (latest vs 20-day avg)
    if len(df) >= 20:
        avg_vol = float(df['volume'].iloc[-20:].mean())
        latest_vol = float(df['volume'].iloc[-1])
        if avg_vol > 0:
            ratio = round(latest_vol / avg_vol, 2)
            conf['volume_ratio'] = ratio
            conf['volume_strong'] = bool(ratio > 1.3)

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

    return conf


def compute_confidence(pattern_quality: float, rr: float, confirmations: Dict) -> float:
    """Confidence 0-1. Pattern quality is base, confirmations add bonuses."""
    # Base: pattern quality (0-1) contributes 50%
    score = pattern_quality * 0.5

    # R:R contributes up to 20%
    score += min(rr / 5.0, 0.2)

    # Each confirmation adds up to 10%
    if confirmations.get('rsi_supportive'):
        score += 0.1
    if confirmations.get('ema_aligned'):
        score += 0.1
    if confirmations.get('volume_strong'):
        score += 0.1
    if confirmations.get('delivery_strong'):
        score += 0.1

    return round(min(score, 1.0), 3)


def upsert_signal(signal: Dict):
    sb = get_supabase_client()
    sb.table('signals').upsert(signal, on_conflict='symbol,pattern,detected_on').execute()


async def run_scanner_for_symbol(symbol: str, target_date: Optional[str] = None, local_csv: Optional[str] = None):
    """Detect patterns, enrich with confirmations, store as signals.
    
    If local_csv is provided, read from file instead of Supabase (faster for bulk scans).
    """
    if local_csv:
        try:
            df = pd.read_csv(local_csv)
            df.columns = [c.strip().lower() for c in df.columns]
            df['ts'] = pd.to_datetime(df['date'])
            for col in ('open', 'high', 'low', 'close', 'volume'):
                df[col] = pd.to_numeric(df[col], errors='coerce')
            df = df.dropna(subset=['ts', 'close']).sort_values('ts').reset_index(drop=True)
            if len(df) > 300:
                df = df.iloc[-300:]
        except Exception:
            return
    else:
        candles = get_candles_for_symbol(symbol, days=300)
        if not candles:
            return
        df = pd.DataFrame(candles)
        df['ts'] = pd.to_datetime(df['ts'])
        df = df.sort_values('ts').reset_index(drop=True)

    # Use latest candle date as detected_on (not today — data might be stale)
    if not target_date:
        target_date = str(df['ts'].iloc[-1].date())

    # Detect and adjust stock splits: >40% single-day price drop
    COMMON_RATIOS = [1.5, 5/3, 2, 3, 4, 5, 10]  # 3:2, 5:3, 2:1, 3:1, 4:1, 5:1, 10:1
    pct_change = df['close'].pct_change()
    splits = df.index[pct_change < -0.40]
    for split_idx in splits:
        raw_ratio = df['close'].iloc[split_idx - 1] / df['close'].iloc[split_idx]
        if raw_ratio < 1.4:
            continue  # already adjusted or not a real split
        # Snap to nearest common split ratio
        ratio = min(COMMON_RATIOS, key=lambda r: abs(r - raw_ratio))
        if abs(ratio - raw_ratio) / ratio > 0.15:
            ratio = round(raw_ratio, 1)  # unusual ratio, use raw
        split_date = str(df['ts'].iloc[split_idx].date())
        logger.info(f"{symbol}: split detected on {split_date}, ratio={ratio:.1f}x — adjusting historical data")

        # Adjust in-memory
        for col in ['open', 'high', 'low', 'close']:
            df.loc[:split_idx - 1, col] = (df.loc[:split_idx - 1, col] / ratio).astype(float)
        df.loc[:split_idx - 1, 'volume'] = (df.loc[:split_idx - 1, 'volume'] * ratio).astype(int)

        # Adjust in Supabase — ALL rows before split date, paginated by year
        try:
            sb = get_supabase_client()
            split_ts = str(df['ts'].iloc[split_idx].date())
            split_year = df['ts'].iloc[split_idx].year
            total_adjusted = 0
            for year in range(2000, split_year + 1):
                start = f'{year}-01-01'
                end = f'{year + 1}-01-01' if year < split_year else split_ts
                batch = sb.table('daily_candles').select('ts, open, high, low, close, volume') \
                    .eq('symbol', symbol).gte('ts', start).lt('ts', end) \
                    .order('ts').limit(1000).execute()
                if not batch.data:
                    continue
                rows = [{
                    'symbol': symbol, 'ts': r['ts'],
                    'open': round(r['open'] / ratio, 2),
                    'high': round(r['high'] / ratio, 2),
                    'low': round(r['low'] / ratio, 2),
                    'close': round(r['close'] / ratio, 2),
                    'volume': int(r['volume'] * ratio),
                } for r in batch.data]
                sb.table('daily_candles').upsert(rows).execute()
                total_adjusted += len(rows)
            logger.info(f"{symbol}: adjusted {total_adjusted} pre-split rows in DB")
            for i in range(0, len(rows), 500):
                sb.table('daily_candles').upsert(rows[i:i+500]).execute()
            logger.info(f"{symbol}: adjusted {len(rows)} pre-split rows in DB")
        except Exception as e:
            logger.warning(f"{symbol}: failed to adjust DB: {e}")

    if len(df) < 20:
        return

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
    # Clean old surfer signals for this stock
    try:
        sb = get_supabase_client()
        sb.table('signals').delete().eq('symbol', symbol).like('pattern', 'Surfer%').execute()
    except Exception:
        pass
    for s in surfers:
        # Only store actionable surfers (ENTRY, NEAR_EMA, EXIT)
        if s['status'] in ('ENTRY', 'NEAR_EMA', 'EXIT', 'SURFING'):
            patterns.append({
                'pattern': f"Surfer {s['ema']}",
                'signal_type': 'SELL' if s['status'] == 'EXIT' else 'BUY',
                'buy_price': s['price'],
                'stop_loss': round(s['ema_value'] * 0.97, 2),
                'target_price': round(s['price'] * 1.10, 2),
                'risk_reward': round(0.10 / 0.03, 1) if s['status'] != 'EXIT' else 0,
                'extra': {
                    'status': s['status'],
                    'ema_period': s['ema_period'],
                    'ema_value': s['ema_value'],
                    'bounces': s['bounces'],
                    'distance_to_trendline_pct': s['distance_pct'],
                    'above_pct': s['above_pct'],
                    'ema_slope': s['ema_slope'],
                    'quality': min(s['bounces'] / 6, 1.0),
                },
            })

    if not patterns:
        return

    # Step 2: Compute indicator confirmations once (same for all patterns of same direction)
    buy_conf = compute_confirmations(df, 'BUY', symbol)
    sell_conf = compute_confirmations(df, 'SELL', symbol)

    # Step 3: Enrich each pattern and store
    count = 0
    for pat in patterns:
        conf = buy_conf if pat['signal_type'] == 'BUY' else sell_conf
        quality = pat.get('extra', {}).get('quality', 0.5)
        rr = pat.get('risk_reward', 0)

        confidence = compute_confidence(quality, rr, conf)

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
            'confirmations': conf,
            'drawing': {
                'points': pat.get('extra', {}).get('drawing_points'),
                'breakout_line': pat.get('extra', {}).get('breakout_line'),
                'breakout_date': pat.get('extra', {}).get('breakout_date'),
                'status': pat.get('extra', {}).get('status'),
                'distance_pct': pat.get('extra', {}).get('distance_to_trendline_pct'),
                'ema_period': pat.get('extra', {}).get('ema_period'),
            },
        }

        try:
            upsert_signal(signal)
            count += 1
            print(f"  {symbol}: {pat['pattern']} {pat['signal_type']} conf={confidence:.2f} "
                  f"R:R={rr} rsi={conf.get('rsi','-')} vol={conf.get('volume_ratio','-')} "
                  f"status={pat.get('extra',{}).get('status','-')}")
        except Exception as e:
            print(f"  {symbol}: error saving {pat['pattern']}: {e}")

    print(f"  {symbol}: {count} signals stored")
