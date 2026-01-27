#!/usr/bin/env python3
"""
Test yfinance with rate limiting
"""
import yfinance as yf
import time

def test_single_stock(symbol):
    """Test one stock with rate limiting"""
    try:
        print(f"📊 Testing {symbol}...")
        ticker = yf.Ticker(symbol)
        
        # Test basic info first
        hist = ticker.history(period="5d")
        if hist.empty:
            print(f"❌ No historical data for {symbol}")
            return False
            
        latest = hist.iloc[-1]
        print(f"✅ {symbol}: Price ₹{latest['Close']:.2f}, Volume {latest['Volume']:,}")
        return True
        
    except Exception as e:
        print(f"❌ {symbol} failed: {e}")
        return False

def main():
    print("🧪 TESTING YFINANCE WITH RATE LIMITING")
    print("=" * 50)
    
    # Test one stock at a time with delays
    test_stocks = ['RELIANCE.NS', 'TCS.NS', 'AAPL']
    successful = 0
    
    for stock in test_stocks:
        if test_single_stock(stock):
            successful += 1
        time.sleep(2)  # 2 second delay between requests
    
    print(f"\n📈 Success Rate: {successful}/{len(test_stocks)}")

if __name__ == "__main__":
    main()
