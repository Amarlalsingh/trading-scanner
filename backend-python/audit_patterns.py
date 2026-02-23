#!/usr/bin/env python3
"""Audit pattern detection quality by sampling real stocks."""

from supabase import create_client
import pandas as pd
import yfinance as yf
from app.insights_engine.patterns.chart_patterns import (
    detect_cup_and_handle, detect_bull_flag, detect_bear_flag,
    detect_head_and_shoulders, detect_inverse_head_and_shoulders,
    detect_double_top, detect_double_bottom, detect_triangle
)

# Read credentials
with open('.env') as f:
    for line in f:
        if line.startswith('SUPABASE_URL='):
            url = line.split('=', 1)[1].strip()
        elif line.startswith('SUPABASE_ANON_KEY='):
            key = line.split('=', 1)[1].strip()

supabase = create_client(url, key)

# Get samples by pattern
result = supabase.table('signals').select('pattern, symbol, drawing').order('detected_on', desc=True).limit(300).execute()

patterns_to_audit = {
    'Cup & Handle': [],
    'Cup & Handle (W)': [],
    'Bull Flag': [],
    'Bear Flag': [],
}

for r in result.data:
    p = r['pattern']
    if p in patterns_to_audit and len(patterns_to_audit[p]) < 10:
        patterns_to_audit[p].append(r['symbol'])

print("=== PATTERN AUDIT ===\n")

for pattern_name, symbols in patterns_to_audit.items():
    if not symbols:
        print(f"{pattern_name}: No samples found\n")
        continue
    
    print(f"\n{pattern_name}: Testing {len(symbols)} samples")
    print(f"Symbols: {', '.join(symbols)}")
    
    # Test first 3 symbols
    for sym in symbols[:3]:
        try:
            # Fetch data
            ticker = yf.Ticker(f"{sym}.NS")
            df = ticker.history(period="1y")
            if df.empty:
                print(f"  {sym}: No data")
                continue
            
            df = df.reset_index()
            df.columns = [c.lower() for c in df.columns]
            df = df.rename(columns={'date': 'ts'})
            
            # Detect pattern
            if 'Cup' in pattern_name:
                result = detect_cup_and_handle(df)
            elif pattern_name == 'Bull Flag':
                result = detect_bull_flag(df)
            elif pattern_name == 'Bear Flag':
                result = detect_bear_flag(df)
            else:
                result = None
            
            if result:
                status = result.get('extra', {}).get('status', 'NO_STATUS')
                rr = result.get('risk_reward', 0)
                quality = result.get('extra', {}).get('quality', 0)
                print(f"  ✓ {sym}: Status={status}, RR={rr}, Quality={quality:.2f}")
            else:
                print(f"  ✗ {sym}: Pattern NOT detected (may have played out)")
        except Exception as e:
            print(f"  ✗ {sym}: Error - {e}")

print("\n=== AUDIT COMPLETE ===")
