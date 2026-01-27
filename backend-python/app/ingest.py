import os
import pandas as pd
from datetime import datetime, date, timedelta
from typing import List, Optional
import time

from .supabase_client import get_supabase_client, upsert_daily_candles, get_last_candle_date

# Try to use india_stocks_api if installed; otherwise fall back to yfinance
try:
    import india_stocks_api as isa  # type: ignore
    HAS_INDIA_API = True
except Exception:
    isa = None
    HAS_INDIA_API = False

try:
    import yfinance as yf
    HAS_YFINANCE = True
except Exception:
    yf = None
    HAS_YFINANCE = False


def _fetch_with_india_api(symbol: str, from_date: str, to_date: str) -> Optional[pd.DataFrame]:
    try:
        if hasattr(isa, 'get_candles'):
            data = isa.get_candles(symbol, start=from_date, end=to_date, interval='1d')
            df = pd.DataFrame(data)
            return df

        # Heuristic: find a client class and attempt to call get_candles
        for attr in dir(isa):
            if 'client' in attr.lower() or 'api' in attr.lower():
                Client = getattr(isa, attr)
                try:
                    client = Client()
                    if hasattr(client, 'get_candles'):
                        data = client.get_candles(symbol, start=from_date, end=to_date, interval='1d')
                        return pd.DataFrame(data)
                except Exception:
                    continue
    except Exception:
        return None
    return None


def _fetch_with_yfinance(symbol: str, from_date: str, to_date: str) -> Optional[pd.DataFrame]:
    try:
        if not HAS_YFINANCE:
            return None
        ticker = symbol
        if not symbol.endswith('.NS') and not symbol.endswith('-EQ'):
            ticker = f"{symbol}.NS"
        df = yf.download(tickers=ticker, start=from_date, end=to_date, interval='1d', progress=False)
        if df is None or df.empty:
            return None
        df = df.reset_index()
        df = df.rename(columns={
            'Date': 'date',
            'Open': 'open',
            'High': 'high',
            'Low': 'low',
            'Close': 'close',
            'Volume': 'volume'
        })
        df['date'] = pd.to_datetime(df['date']).dt.date
        return df[['date', 'open', 'high', 'low', 'close', 'volume']]
    except Exception:
        return None


def fetch_daily_candles(symbol: str, from_date: str, to_date: str) -> Optional[pd.DataFrame]:
    if HAS_INDIA_API:
        df = _fetch_with_india_api(symbol, from_date, to_date)
        if df is not None:
            return df
    return _fetch_with_yfinance(symbol, from_date, to_date)


def ingest_daily_data(symbols: List[str]):
    """Synchronous ingest: fetch candles and upsert to Supabase."""
    supabase = get_supabase_client()

    for symbol in symbols:
        try:
            print(f"Processing {symbol}...")

            last_date = get_last_candle_date(symbol)
            if last_date:
                from_date = (datetime.strptime(last_date, '%Y-%m-%d').date() + timedelta(days=1)).strftime('%Y-%m-%d')
            else:
                from_date = (date.today() - timedelta(days=730)).strftime('%Y-%m-%d')

            to_date = date.today().strftime('%Y-%m-%d')
            print(f"Fetching data for {symbol} from {from_date} to {to_date}")

            df = fetch_daily_candles(symbol, from_date, to_date)

            if df is not None and not df.empty:
                candles_data = df.to_dict('records')
                upsert_daily_candles(symbol, candles_data)
                print(f"Upserted {len(candles_data)} candles for {symbol}")
            else:
                print(f"No data found for {symbol}")

            time.sleep(0.5)

        except Exception as e:
            print(f"Error processing {symbol}: {e}")
            continue


if __name__ == "__main__":
    ingest_daily_data(["RELIANCE"]) 
import os
import pandas as pd
from datetime import datetime, date, timedelta
from typing import List, Optional
try:
    from ShoonyaApi import NorenApi
except Exception:
    # If ShoonyaApi isn't installed in the environment, provide a harmless placeholder
    # so the module can be imported during tests. The placeholder methods raise
    import os
    import pandas as pd
    from datetime import datetime, date, timedelta
    from typing import List, Optional
    import time

    from .supabase_client import get_supabase_client, upsert_daily_candles, get_last_candle_date

    # Try to use india_stocks_api if installed; otherwise fall back to yfinance
    try:
        import india_stocks_api as isa  # type: ignore
        HAS_INDIA_API = True
    except Exception:
        isa = None
        HAS_INDIA_API = False

    try:
        import yfinance as yf
        HAS_YFINANCE = True
    except Exception:
        yf = None
        HAS_YFINANCE = False


    def _fetch_with_india_api(symbol: str, from_date: str, to_date: str) -> Optional[pd.DataFrame]:
        # Best-effort adapter for india_stocks_api package; adapt depending on available API
        try:
            if hasattr(isa, 'get_candles'):
                data = isa.get_candles(symbol, start=from_date, end=to_date, interval='1d')
                df = pd.DataFrame(data)
                return df
            # Fallback: try a client class name heuristics
            for attr in dir(isa):
                if 'client' in attr.lower() or 'api' in attr.lower():
                    Client = getattr(isa, attr)
                    try:
                        client = Client()
                        if hasattr(client, 'get_candles'):
                            data = client.get_candles(symbol, start=from_date, end=to_date, interval='1d')
                            return pd.DataFrame(data)
                    except Exception:
                        continue
        except Exception:
            return None
        return None


    def _fetch_with_yfinance(symbol: str, from_date: str, to_date: str) -> Optional[pd.DataFrame]:
        try:
            if not HAS_YFINANCE:
                return None
            # yfinance expects ticker symbols; for NSE symbols users may need suffix like .NS
            ticker = symbol
            if not symbol.endswith('.NS') and not symbol.endswith('-EQ'):
                ticker = f"{symbol}.NS"
            df = yf.download(tickers=ticker, start=from_date, end=to_date, interval='1d', progress=False)
            if df is None or df.empty:
                return None
            df = df.reset_index()
            df = df.rename(columns={
                'Date': 'date',
                'Open': 'open',
                'High': 'high',
                'Low': 'low',
                'Close': 'close',
                'Volume': 'volume'
            })
            # Ensure date column is date-only
            df['date'] = pd.to_datetime(df['date']).dt.date
            return df[['date', 'open', 'high', 'low', 'close', 'volume']]
        except Exception:
            return None


    def fetch_daily_candles(symbol: str, from_date: str, to_date: str) -> Optional[pd.DataFrame]:
        """Fetch daily candles using india_stocks_api when available, else yfinance."""
        # Try india_stocks_api first
        if HAS_INDIA_API:
            df = _fetch_with_india_api(symbol, from_date, to_date)
            if df is not None:
                return df

        # Fallback to yfinance
        return _fetch_with_yfinance(symbol, from_date, to_date)


    def ingest_daily_data(symbols: List[str]):
        """Ingest daily data for given symbols (synchronous).

        This function fetches EOD candles for each symbol and upserts them into
        Supabase via `upsert_daily_candles`.
        """
        supabase = get_supabase_client()

        for symbol in symbols:
            try:
                print(f"Processing {symbol}...")

                # Get last candle date
                last_date = get_last_candle_date(symbol)

                if last_date:
                    # Incremental update
                    from_date = (datetime.strptime(last_date, '%Y-%m-%d').date() + timedelta(days=1)).strftime('%Y-%m-%d')
                else:
                    # Full backfill (2 years)
                    from_date = (date.today() - timedelta(days=730)).strftime('%Y-%m-%d')

                to_date = date.today().strftime('%Y-%m-%d')

                print(f"Fetching data for {symbol} from {from_date} to {to_date}")

                df = fetch_daily_candles(symbol, from_date, to_date)

                if df is not None and not df.empty:
                    # Convert to list of dicts
                    candles_data = df.to_dict('records')

                    # Upsert to database
                    result = upsert_daily_candles(symbol, candles_data)
                    print(f"Upserted {len(candles_data)} candles for {symbol}")
                else:
                    print(f"No data found for {symbol}")

                # Rate limiting
                time.sleep(0.5)

            except Exception as e:
                print(f"Error processing {symbol}: {e}")
                continue


if __name__ == "__main__":
    ingest_daily_data(["RELIANCE"]) 
