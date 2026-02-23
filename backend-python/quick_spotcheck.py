#!/usr/bin/env python3
"""
Quick pattern spot-check - shows pattern details without charts.
Run this to verify pattern quality and identify issues.
"""
import os
import sys
import random
from supabase import create_client
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.getenv('SUPABASE_URL')
SUPABASE_KEY = os.getenv('SUPABASE_ANON_KEY')
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

def check_pattern(pattern_name: str, limit: int = 10):
    """Fetch and display pattern samples."""
    response = supabase.table('signals').select('*').eq('pattern', pattern_name).order('created_at', desc=True).limit(100).execute()
    
    if not response.data:
        print(f"  ⚠️  No samples found")
        return
    
    # Random sample
    samples = random.sample(response.data, min(limit, len(response.data)))
    print(f"  Found {len(response.data)} total, showing {len(samples)} samples:\n")
    
    for i, signal in enumerate(samples, 1):
        extra = signal.get('extra', {})
        status = extra.get('status', 'N/A')
        quality = extra.get('quality', 'N/A')
        
        print(f"  {i}. {signal['symbol']}")
        print(f"     Status: {status} | RR: {signal['risk_reward']:.2f} | Quality: {quality}")
        print(f"     Price: ₹{signal['buy_price']} | SL: ₹{signal['stop_loss']} | Target: ₹{signal['target_price']}")
        
        # Show pattern-specific details
        if 'pole_gain_pct' in extra:
            print(f"     Pole Gain: {extra['pole_gain_pct']}%")
        if 'neckline' in extra:
            print(f"     Neckline: ₹{extra['neckline']}")
        if 'contraction_ratio' in extra:
            print(f"     Contraction: {extra['contraction_ratio']}x")
        
        print()

def main():
    patterns = [
        'Cup & Handle',
        'Bull Flag',
        'Bear Flag',
        'Head & Shoulders',
        'Inverse Head & Shoulders',
        'Double Top',
        'Double Bottom',
        'VCP'
    ]
    
    print("=" * 60)
    print("PATTERN SPOT-CHECK")
    print("=" * 60)
    
    for pattern in patterns:
        print(f"\n📊 {pattern}")
        print("-" * 60)
        check_pattern(pattern, limit=5)
    
    print("\n" + "=" * 60)
    print("✅ Spot-check complete!")
    print("\nREVIEW CHECKLIST:")
    print("- Are statuses appropriate? (FORMING/NEAR_BREAKOUT/BREAKOUT)")
    print("- Are RR ratios reasonable? (>1.5)")
    print("- Do pattern-specific metrics make sense?")
    print("- Any obvious false positives?")

if __name__ == '__main__':
    main()
