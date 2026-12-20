"""Cloudflare R2 storage for OHLCV candle CSVs."""
import os
import boto3
from botocore.config import Config

ACCOUNT_ID = os.getenv('R2_ACCOUNT_ID', '57c81412dfd26daa4415ddb7518be3b0')
ACCESS_KEY  = os.getenv('R2_ACCESS_KEY_ID')
SECRET_KEY  = os.getenv('R2_SECRET_ACCESS_KEY')
BUCKET      = os.getenv('R2_BUCKET', 'nse-candles')
PUBLIC_URL  = os.getenv('R2_PUBLIC_URL', '').strip().rstrip('/')  # e.g. https://pub-xxx.r2.dev

_client = None

def get_r2_client():
    global _client
    if _client is None:
        _client = boto3.client(
            's3',
            endpoint_url=f'https://{ACCOUNT_ID}.r2.cloudflarestorage.com',
            aws_access_key_id=ACCESS_KEY,
            aws_secret_access_key=SECRET_KEY,
            config=Config(signature_version='s3v4'),
            region_name='auto',
        )
    return _client


def upload_csv(symbol: str, csv_path: str) -> bool:
    """Upload a symbol's CSV to R2. Returns True on success."""
    try:
        key = f'candles/{symbol.lower()}.csv'
        get_r2_client().upload_file(
            csv_path, BUCKET, key,
            ExtraArgs={'ContentType': 'text/csv', 'CacheControl': 'public, max-age=86400'},
        )
        return True
    except Exception as e:
        import logging
        logging.getLogger('r2_storage').warning('R2 upload failed for %s: %s', symbol, e)
        return False


def download_csv(symbol: str) -> str | None:
    """Download a symbol's CSV from R2 to a temp file. Returns path or None."""
    try:
        import tempfile
        key = f'candles/{symbol.lower()}.csv'
        tmp = tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False)
        tmp.close()
        get_r2_client().download_file(BUCKET, key, tmp.name)
        return tmp.name
    except Exception:
        return None


def upload_cache_version():
    """Write a timestamp to R2 that frontend uses as cache buster."""
    try:
        import tempfile, time
        ts = str(int(time.time()))
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as tmp:
            tmp.write(ts)
        get_r2_client().upload_file(
            tmp.name, BUCKET, 'cache_version.txt',
            ExtraArgs={'ContentType': 'text/plain', 'CacheControl': 'no-cache'},
        )
        import os; os.unlink(tmp.name)
        return ts
    except Exception:
        return None


def candle_url(symbol: str) -> str:
    """Public URL for a symbol's CSV."""
    return f'{PUBLIC_URL}/candles/{symbol.lower()}.csv'
