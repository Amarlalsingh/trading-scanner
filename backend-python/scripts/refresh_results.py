#!/usr/bin/env python3
"""Morning refresh: fetch BSE result calendar, cache in Supabase, send WhatsApp notification.

Runs at 8:45 AM IST via GitHub Actions.
"""
import logging
import os
import sys
from datetime import datetime, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("refresh_results")


def main():
    from app.supabase_client import get_supabase_client
    from app.news import fetch_news_for_symbols

    sb = get_supabase_client()

    # Get watchlist
    wl = sb.table('watchlist').select('symbol').execute()
    symbols = [row['symbol'] for row in wl.data] if wl.data else []
    if not symbols:
        logger.info("No watchlist stocks")
        return

    # Fetch from BSE
    logger.info(f"Fetching results for {len(symbols)} watchlist stocks...")
    news = fetch_news_for_symbols(symbols)
    results = news.get('results', [])
    logger.info(f"Found {len(results)} upcoming results")

    # Cache in Supabase
    if results:
        rows = [{"symbol": r["symbol"], "company": r.get("company", ""), "meeting_date": r["meeting_date"]} for r in results]
        sb.table('result_calendar').upsert(rows).execute()
        logger.info(f"Cached {len(rows)} results")

    # Send WhatsApp notification
    today = datetime.now().strftime('%d %b %Y')
    tomorrow = (datetime.now() + timedelta(days=1)).strftime('%d %b %Y')

    today_results = [r for r in results if r['meeting_date'] == today]
    tomorrow_results = [r for r in results if r['meeting_date'] == tomorrow]

    if today_results or tomorrow_results:
        from app.notify import send_whatsapp_message
        lines = ["📊 *Result Calendar*\n"]
        if today_results:
            lines.append("*Today:*")
            for r in today_results:
                lines.append(f"• {r['symbol']} — {r.get('company', '')}")
            lines.append("")
        if tomorrow_results:
            lines.append("*Tomorrow:*")
            for r in tomorrow_results:
                lines.append(f"• {r['symbol']} — {r.get('company', '')}")

        msg = "\n".join(lines)
        if send_whatsapp_message(msg):
            logger.info("WhatsApp notification sent")
        else:
            logger.info("WhatsApp not configured or failed")
    else:
        logger.info("No results today/tomorrow for watchlist stocks")


if __name__ == "__main__":
    main()
