import os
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


def get_candles_for_symbol(symbol: str, days: int = 500) -> list:
    """Get recent candles — from local EOD2 CSV or R2."""
    import pandas as pd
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

    # Fallback: fetch from R2
    r2_url = os.getenv('R2_PUBLIC_URL', '').strip() or 'https://trading-scanner.amarlalsingh1503.workers.dev'
    if r2_url:
        try:
            import httpx
            resp = httpx.get(f'{r2_url}/candles/{symbol.lower()}.csv', timeout=10)
            if resp.status_code == 200:
                lines = resp.text.strip().split('\n')
                rows = []
                for line in lines[1:]:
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
