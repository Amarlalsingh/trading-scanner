# Trading Scanner Backend

Python FastAPI backend for the Trading Scanner system.

## Setup

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure environment:**
   ```bash
   cp .env.example .env
   # Edit .env with your credentials
   ```

3. **Run the server:**
   ```bash
   uvicorn app.main:app --reload
   ```

## Environment Variables

- `SUPABASE_URL`: Your Supabase project URL
- `SUPABASE_SERVICE_ROLE_KEY`: Service role key for database access
- `SHOONYA_*`: Shoonya API credentials

## API Endpoints

- `GET /api/ohlc?symbol=XXX` - Get OHLC data for charts
- `GET /api/insights?symbol=XXX` - Get insights for a symbol
- `GET /api/signals` - Get recent trade signals
- `POST /api/upload-screened` - Upload screened stocks CSV
- `POST /api/trigger_backfill` - Trigger data backfill
- `POST /api/run_scanner` - Run insight scanner

## Docker

```bash
docker build -t trading-scanner-backend .
docker run -p 8000:8000 --env-file .env trading-scanner-backend
```

## TODO: Split Adjustment in Ingestion

EOD2 CSVs are NOT retroactively split-adjusted. Stocks like TMPV show pre-split prices (1179) 
instead of adjusted (~706). This breaks weekly trendline detection spanning pre/post split periods.

Fix needed in `ingest.py`:
1. During `ingest_symbol`, detect splits (>30% single-day close drop)
2. Calculate split ratio from common ratios (2:1, 3:1, 5:3, etc.)
3. Adjust all prior rows (open/high/low/close ÷ ratio, volume × ratio) before upserting
4. The scanner's in-memory adjustment in `run_scanner_for_symbol` can then be removed

Affected stocks: Any stock that split after its initial ingestion (TMPV, DELPHIFX, etc.)
