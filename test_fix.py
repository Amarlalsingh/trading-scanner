#!/usr/bin/env python3
import yfinance as yf
import time

def test_yahoo_finance():
    """Test Yahoo Finance with proper error handling"""
    print("🧪 Testing Yahoo Finance Fix")
    print("=" * 30)
    
    test_symbols = ["AAPL", "RELIANCE.NS", "TCS.NS"]
    
    for symbol in test_symbols:
        try:
            print(f"\n📊 Testing {symbol}...")
            ticker = yf.Ticker(symbol)
            
            # Test historical data first (more reliable)
            hist = ticker.history(period="1d", timeout=10)
            if not hist.empty:
                latest = hist.iloc[-1]
                print(f"✅ {symbol}: Price ${latest['Close']:.2f}, Volume {latest['Volume']:,}")
            else:
                print(f"❌ {symbol}: No historical data")
                
        except Exception as e:
            print(f"❌ {symbol}: Error - {e}")
        
        time.sleep(1)  # Rate limiting

if __name__ == "__main__":
    test_yahoo_finance()
