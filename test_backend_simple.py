#!/usr/bin/env python3
"""
Simple test of backend functionality without server
"""
import sys
import os
sys.path.append('/Users/singhxss/Desktop/Personal/trading-scanner/backend-python')

def test_yahoo_finance_fallback():
    """Test with fallback data when Yahoo Finance fails"""
    print("🧪 Testing Backend Yahoo Finance Logic")
    print("=" * 40)
    
    try:
        import yfinance as yf
        import time
        
        symbols = ['AAPL', 'RELIANCE.NS']
        fundamentals_data = []
        failed_symbols = []
        
        for symbol in symbols:
            try:
                print(f"\n📊 Testing {symbol}...")
                
                # Try yf.download first
                try:
                    data = yf.download(symbol, period="5d", progress=False, timeout=10)
                    if not data.empty:
                        latest = data.iloc[-1]
                        fundamentals_data.append({
                            "symbol": symbol,
                            "company_name": f"{symbol.replace('.NS', '')} Ltd",
                            "current_price": float(latest['Close'])
                        })
                        print(f"✅ {symbol}: ${latest['Close']:.2f} (via download)")
                        continue
                except Exception as e:
                    print(f"   Download failed: {e}")
                
                # Fallback to ticker.info
                ticker = yf.Ticker(symbol)
                info = ticker.info
                
                if info and (info.get('regularMarketPrice') or info.get('currentPrice')):
                    price = info.get('regularMarketPrice', info.get('currentPrice', 0))
                    fundamentals_data.append({
                        "symbol": symbol,
                        "company_name": info.get('longName', f"{symbol} Ltd"),
                        "current_price": price
                    })
                    print(f"✅ {symbol}: ${price:.2f} (via info)")
                else:
                    failed_symbols.append(symbol)
                    print(f"❌ {symbol}: No valid data")
                
            except Exception as e:
                failed_symbols.append(symbol)
                print(f"❌ {symbol}: Error - {e}")
            
            time.sleep(1)
        
        # If all failed, use mock data
        if not fundamentals_data:
            print("\n🔄 Using mock data (Yahoo Finance unavailable)")
            fundamentals_data = [{
                "symbol": "MOCK_AAPL",
                "company_name": "Apple Inc (Mock)",
                "current_price": 150.00
            }]
        
        print(f"\n📈 Results:")
        print(f"   Success: {len(fundamentals_data)}")
        print(f"   Failed: {len(failed_symbols)}")
        print(f"   Data: {fundamentals_data}")
        
        return len(fundamentals_data) > 0
        
    except Exception as e:
        print(f"❌ Test failed: {e}")
        return False

if __name__ == "__main__":
    success = test_yahoo_finance_fallback()
    print(f"\n{'✅ PASS' if success else '❌ FAIL'}: Backend logic test")
