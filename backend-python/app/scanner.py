"""Unified scanner: detect patterns → enrich with indicator confirmations → store signals."""
import pandas as pd
import ta
from datetime import date
from typing import List, Dict, Optional

from .supabase_client import get_supabase_client, get_candles_for_symbol
from .insights_engine.patterns.chart_patterns import scan_patterns


def compute_confirmations(df: pd.DataFrame, signal_type: str) -> Dict:
    """Check RSI, EMA alignment, and volume for a given signal direction."""
    conf = {}

    # RSI
    if len(df) >= 14:
        rsi = ta.momentum.RSIIndicator(df['close'], window=14).rsi().iloc[-1]
        if not pd.isna(rsi):
            conf['rsi'] = round(rsi, 1)
            if signal_type == 'BUY':
                conf['rsi_supportive'] = rsi < 45  # not overbought
            else:
                conf['rsi_supportive'] = rsi > 55  # not oversold

    # EMA alignment (price vs 20 EMA)
    if len(df) >= 20:
        ema20 = ta.trend.EMAIndicator(df['close'], window=20).ema_indicator().iloc[-1]
        if not pd.isna(ema20):
            price = df['close'].iloc[-1]
            conf['ema20'] = round(ema20, 2)
            conf['ema_aligned'] = (price > ema20) if signal_type == 'BUY' else (price < ema20)

    # Volume confirmation (latest vs 20-day avg)
    if len(df) >= 20:
        avg_vol = df['volume'].iloc[-20:].mean()
        latest_vol = df['volume'].iloc[-1]
        if avg_vol > 0:
            ratio = round(latest_vol / avg_vol, 2)
            conf['volume_ratio'] = ratio
            conf['volume_strong'] = ratio > 1.3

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

    return round(min(score, 1.0), 3)


def upsert_signal(signal: Dict):
    sb = get_supabase_client()
    sb.table('signals').upsert(signal, on_conflict='symbol,pattern,detected_on').execute()


async def run_scanner_for_symbol(symbol: str, target_date: Optional[str] = None):
    """Detect patterns, enrich with confirmations, store as signals."""
    if not target_date:
        target_date = date.today().isoformat()

    candles = get_candles_for_symbol(symbol, days=100)
    if not candles:
        return

    df = pd.DataFrame(candles)
    df['ts'] = pd.to_datetime(df['ts'])
    df = df.sort_values('ts').reset_index(drop=True)

    if len(df) < 20:
        return

    # Step 1: Detect patterns
    patterns = scan_patterns(df, symbol)

    if not patterns:
        return

    # Step 2: Compute indicator confirmations once (same for all patterns of same direction)
    buy_conf = compute_confirmations(df, 'BUY')
    sell_conf = compute_confirmations(df, 'SELL')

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
            'drawing': pat.get('extra', {}).get('drawing_points'),
        }

        try:
            upsert_signal(signal)
            count += 1
            print(f"  {symbol}: {pat['pattern']} {pat['signal_type']} conf={confidence:.2f} "
                  f"R:R={rr} rsi={conf.get('rsi','-')} vol={conf.get('volume_ratio','-')}")
        except Exception as e:
            print(f"  {symbol}: error saving {pat['pattern']}: {e}")

    print(f"  {symbol}: {count} signals stored")
