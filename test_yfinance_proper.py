#!/usr/bin/env python3
import yfinance as yf
import time

def test_basic():
    """Test basic yfinance functionality"""
    print("🧪 TESTING YFINANCE PROPERLY")
    print("=" * 40)
    
    # Test US stocks first
    tickers = ["AAPL", "MSFT", "GOOGL"]
    
    for t in tickers:
        try:
            print(f"\n📊 Testing {t}...")
            ticker = yf.Ticker(t)
            df = ticker.history(period="5d", timeout=10, proxy=None)
            
            if not df.empty:
                latest = df.iloc[-1]
                print(f"✅ {t}: ${latest['Close']:.2f}, Volume: {latest['Volume']:,}")
            else:
                print(f"❌ {t}: Empty data")
                
        except Exception as e:
            print(f"❌ Failed {t}: {e}")
        time.sleep(1)
    
    # Test Indian stocks
    print(f"\n🇮🇳 Testing Indian stocks...")
    indian_tickers = ["RELIANCE.NS", "TCS.NS", "INFY.NS"]
    
    for t in indian_tickers:
        try:
            print(f"\n📊 Testing {t}...")
            ticker = yf.Ticker(t)
            df = ticker.history(period="5d", timeout=10, proxy=None)
            
            if not df.empty:
                latest = df.iloc[-1]
                print(f"✅ {t}: ₹{latest['Close']:.2f}, Volume: {latest['Volume']:,}")
            else:
                print(f"❌ {t}: Empty data")
                
        except Exception as e:
            print(f"❌ Failed {t}: {e}")
        time.sleep(1)

def test_download_method():
    """Test yf.download method"""
    print(f"\n🔄 Testing yf.download method...")
    try:
        data = yf.download("AAPL", period="5d", progress=False)
        if not data.empty:
            print(f"✅ Download method works: {len(data)} days")
        else:
            print(f"❌ Download method failed")
    except Exception as e:
        print(f"❌ Download error: {e}")

if __name__ == "__main__":
    test_basic()
    test_download_method()
