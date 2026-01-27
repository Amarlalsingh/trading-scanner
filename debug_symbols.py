#!/usr/bin/env python3
"""
Debug symbol formats for yfinance
"""
import yfinance as yf

def test_symbol_variations(base_symbol):
    """Test different symbol formats"""
    variations = [
        base_symbol,
        f"{base_symbol}.NS",
        f"{base_symbol}.BO", 
        f"{base_symbol}.BSE"
    ]
    
    print(f"\n🔍 Testing variations for {base_symbol}:")
    
    for symbol in variations:
        try:
            ticker = yf.Ticker(symbol)
            hist = ticker.history(period="1d")
            
            if not hist.empty:
                price = hist['Close'].iloc[-1]
                print(f"✅ {symbol}: ₹{price:.2f}")
                return symbol
            else:
                print(f"❌ {symbol}: No data")
        except Exception as e:
            print(f"❌ {symbol}: {str(e)[:50]}...")
    
    return None

def main():
    print("🧪 DEBUGGING SYMBOL FORMATS")
    print("=" * 40)
    
    # Test problematic symbols
    test_symbols = ['RELIANCE', '360ONE', 'TCS']
    
    working_symbols = {}
    
    for symbol in test_symbols:
        working = test_symbol_variations(symbol)
        if working:
            working_symbols[symbol] = working
    
    print(f"\n✅ WORKING SYMBOLS:")
    for original, working in working_symbols.items():
        print(f"   {original} → {working}")

if __name__ == "__main__":
    main()
