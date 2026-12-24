#!/usr/bin/env python3
"""Morning refresh: fetch the result dates of every F&O and watchlist stock (app/result_calendar.py), cache them in
Supabase, send the WhatsApp notification for watchlist stocks.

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
    from app import result_calendar as rc
    from app.supabase_client import get_supabase_client

    sb = get_supabase_client()
    ist_today = (datetime.utcnow() + timedelta(hours=5, minutes=30)).date()
    fno, extra = rc.symbols_to_watch(sb)
    try:
        rows, _ = rc.fetch(fno + extra, ist_today)
    except RuntimeError as e:
        logger.error("%s; keeping the dates we have", e)
        return
    rc.save(sb, rows, ist_today)

    # WhatsApp is about the watchlist only
    wl = {row['symbol'].upper() for row in (sb.table('watchlist').select('symbol').execute().data or [])}
    results = [r for r in rows if r['symbol'] in wl]

    # Send WhatsApp notification
    today = ist_today.isoformat()
    tomorrow = (ist_today + timedelta(days=1)).isoformat()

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
