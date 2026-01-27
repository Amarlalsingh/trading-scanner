#!/usr/bin/env python3
"""
Test yfinance API locally before deployment
"""
import yfinance as yf

def fix_symbol(symbol: str) -> str:
    """Fix symbol format for different exchanges"""
    indian_stocks = [
        'RELIANCE', 'TCS', 'INFY', 'HDFCBANK', 'ICICIBANK', 'SBIN', 'ITC', 'LT', 
        'KOTAKBANK', 'BHARTIARTL', 'ASIANPAINT', 'MARUTI', 'TITAN', 'NESTLEIND',
        'ULTRACEMCO', 'BAJFINANCE', 'HCLTECH', 'WIPRO', 'TECHM', 'POWERGRID',
        '360ONE', 'ADANIENT', 'ADANIPORTS', 'APOLLOHOSP', 'AXISBANK'
    ]
    
    clean_symbol = symbol.upper().strip()
    if clean_symbol in indian_stocks and not clean_symbol.endswith(('.NS', '.BO')):
        return f"{clean_symbol}.NS"
    return clean_symbol

def test_stocks():
    """Test various stocks"""
    test_symbols = ['RELIANCE', '360ONE', 'AAPL', 'GOOGL', 'TCS', 'BADSTOCK']
    
    print("🧪 TESTING YFINANCE API LOCALLY")
    print("=" * 50)
    
    successful = []
    failed = []
    
    for symbol in test_symbols:
        try:
            fixed_symbol = fix_symbol(symbol)
            print(f"\n📊 Testing {symbol} → {fixed_symbol}")
            
            ticker = yf.Ticker(fixed_symbol)
            info = ticker.info
            
            # Check if we got valid data
            if not info or info.get('regularMarketPrice') is None:
                print(f"❌ No valid data for {symbol}")
                failed.append(symbol)
                continue
            
            # Test fundamentals
            company_name = info.get('longName', info.get('shortName', f"{symbol} Ltd"))
            market_cap = info.get('marketCap', 0)
            pe_ratio = info.get('trailingPE', info.get('forwardPE', 0))
            current_price = info.get('regularMarketPrice', info.get('currentPrice', 0))
            
            print(f"✅ {company_name}")
            print(f"   Price: ₹{current_price}")
            print(f"   Market Cap: {market_cap:,}")
            print(f"   P/E: {pe_ratio}")
            
            successful.append(symbol)
            
            # Test OHLC data
            hist = ticker.history(period="5d")
            if not hist.empty:
                print(f"   OHLC: {len(hist)} days available")
            else:
                print(f"   ⚠️  No OHLC data")
                
        except Exception as e:
            print(f"❌ Error with {symbol}: {e}")
            failed.append(symbol)
    
    print(f"\n📈 RESULTS:")
    print(f"✅ Successful: {successful}")
    print(f"❌ Failed: {failed}")
    print(f"📊 Success Rate: {len(successful)}/{len(test_symbols)}")

if __name__ == "__main__":
    test_stocks()
