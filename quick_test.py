import yfinance as yf

print('Testing yfinance download method...')
try:
    data = yf.download('AAPL', period='1d', progress=False)
    if not data.empty:
        print(f'✅ AAPL works: ${data.iloc[-1]["Close"]:.2f}')
    else:
        print('❌ AAPL failed - empty data')
except Exception as e:
    print(f'❌ AAPL error: {e}')

print('\nTesting Indian stock...')
try:
    data = yf.download('RELIANCE.NS', period='1d', progress=False)
    if not data.empty:
        print(f'✅ RELIANCE works: ₹{data.iloc[-1]["Close"]:.2f}')
    else:
        print('❌ RELIANCE failed - empty data')
except Exception as e:
    print(f'❌ RELIANCE error: {e}')
