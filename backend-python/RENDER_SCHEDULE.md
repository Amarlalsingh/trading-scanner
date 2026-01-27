Render scheduled job for daily scans
===================================

This file documents how to schedule the `daily_run.py` script on Render (post-close daily scans).

Recommended command
-------------------

Use Render's Scheduled Job (Dashboard → New → Scheduled Job) and set the start command to:

```bash
python3 backend-python/scripts/daily_run.py --parallel 6
```

Schedule (example)
------------------

Market close (~15:30 IST). Run a post-close job at ~16:05 IST to allow settlements and data availability.
Convert to UTC for Render's cron schedule. Example: 16:05 IST = 10:35 UTC.

Run on weekdays (Mon–Fri):

```
35 10 * * 1-5
```

Environment
-----------

Add these environment variables in the Render job settings (or link to a secret):

- `SUPABASE_URL`
- `SUPABASE_KEY`
- `SHOONYA_USERNAME` / `SHOONYA_PASSWORD` (if using Shoonya)
- any other env vars used by `backend-python/app` or `app/ingest.py`

Logging & retries
------------------

- Enable log streaming in Render to monitor runs.
- For transient failures, rely on Render's retry/backoff options or add retry logic in `daily_run.py`.

Testing locally
---------------

Run a quick local test:

```bash
python3 backend-python/scripts/daily_run.py --limit 5 --parallel 2
```

Notes
-----
- The script reads symbols from `EQUITY_L.csv` at the repo root. Ensure this file is present in the deployed repo or mounted before the job runs.
- If you later move symbol management to Supabase, update the script to query the table instead.
