import os
from datetime import date
from supabase import create_client, Client
from typing import Optional

_supabase_client: Optional[Client] = None

def get_supabase_client() -> Client:
    """Get Supabase client singleton"""
    global _supabase_client
    
    if _supabase_client is None:
        url = os.getenv("SUPABASE_URL")
        key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        
        if not url or not key:
            raise ValueError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set")
        
        _supabase_client = create_client(url, key)
    
    return _supabase_client

def upsert_daily_candles(symbol: str, candles_data: list) -> dict:
    """No-op: daily_candles table removed, candles stored in R2."""
    return {}

def get_last_candle_date(symbol: str) -> Optional[str]:
    """Get last candle date from local EOD2 CSV."""
    from .ingest import EOD2_DAILY_DIR
    import pandas as pd
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
    for fname in [f'{symbol.lower()}.csv', f'{symbol}.csv']:
        csv_path = os.path.join(eod2_dir, fname)
        if os.path.isfile(csv_path):
            try:
                df = pd.read_csv(csv_path, usecols=[0])
                return str(pd.to_datetime(df.iloc[-1, 0]).date())
            except Exception:
                pass
    return None

def get_candles_for_symbol(symbol: str, days: int = 100) -> list:
    """Get recent candles for a symbol — fetches from R2 CSV (primary) or EOD2 local files."""
    import pandas as pd

    # Try local EOD2 CSV first (fastest, used during GitHub Actions)
    from .ingest import EOD2_DAILY_DIR
    eod2_dir = os.path.abspath(EOD2_DAILY_DIR)
    for fname in [f'{symbol.lower()}.csv', f'{symbol}.csv']:
        csv_path = os.path.join(eod2_dir, fname)
        if os.path.isfile(csv_path):
            try:
                df = pd.read_csv(csv_path)
                df.columns = [c.strip().lower() for c in df.columns]
                df['ts'] = pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d')
                for col in ('open', 'high', 'low', 'close', 'volume'):
                    df[col] = pd.to_numeric(df[col], errors='coerce')
                df = df.dropna(subset=['ts', 'close']).sort_values('ts')
                if days:
                    df = df.iloc[-days:]
                return df[['ts', 'open', 'high', 'low', 'close', 'volume']].to_dict('records')
            except Exception:
                pass

    # Try R2 via Cloudflare Worker
    r2_url = os.getenv('R2_PUBLIC_URL', 'https://trading-scanner.amarlalsingh1503.workers.dev')
    if r2_url:
        try:
            import httpx
            resp = httpx.get(f'{r2_url}/candles/{symbol.lower()}.csv', timeout=10)
            if resp.status_code == 200:
                lines = resp.text.strip().split('\n')
                rows = []
                for line in lines[1:]:  # skip header
                    parts = line.split(',')
                    if len(parts) >= 6:
                        rows.append({'ts': parts[0], 'open': float(parts[1] or 0),
                                     'high': float(parts[2] or 0), 'low': float(parts[3] or 0),
                                     'close': float(parts[4] or 0), 'volume': int(float(parts[5] or 0))})
                if rows:
                    return rows[-days:] if days else rows
        except Exception:
            pass

    return []

def insert_insight(insight_data: dict) -> dict:
    """Insert or update an insight"""
    supabase = get_supabase_client()
    result = supabase.table('insights').upsert(insight_data).execute()
    return result

def insert_signal(signal_data: dict) -> dict:
    """Insert a detected signal"""
    supabase = get_supabase_client()
    result = supabase.table('detected_signals').insert(signal_data).execute()
    return result

def upsert_stock_score(score_data: dict) -> dict:
    """Upsert stock daily score"""
    supabase = get_supabase_client()
    result = supabase.table('stock_daily_scores').upsert(score_data).execute()
    return result
