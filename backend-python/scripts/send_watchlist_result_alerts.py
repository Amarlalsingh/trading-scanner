#!/usr/bin/env python3
"""Send watchlist-specific result alerts via Telegram direct messages.

Modes:
  --mode reminder   Send T-1 alerts for tomorrow's results
  --mode live       Send same-day live alerts when a result filing is detected
"""
import argparse
import logging
import os
import sys
from collections import defaultdict
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("watchlist_result_alerts")


def _sb():
    from app.supabase_client import get_supabase_client
    return get_supabase_client()


def _fetch_result_history(symbols: list[str]) -> dict[str, dict]:
    if not symbols:
        return {}
    rows = _sb().table('result_history').select('symbol, data').in_('symbol', symbols).execute()
    return {row['symbol']: row.get('data') or {} for row in (rows.data or [])}


def _fetch_concall(symbols: list[str]) -> dict[str, list[dict]]:
    if not symbols:
        return {}
    rows = _sb().table('concall_guidance').select('symbol, quarter, tone').in_('symbol', symbols).execute()
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in (rows.data or []):
        grouped[row['symbol']].append(row)
    for symbol in grouped:
        grouped[symbol].sort(key=lambda row: row.get('quarter', ''), reverse=True)
    return grouped


def _fetch_calendar(meeting_date: str) -> dict[str, dict]:
    rows = _sb().table('result_calendar').select('symbol, company, meeting_date').eq('meeting_date', meeting_date).execute()
    return {row['symbol']: row for row in (rows.data or [])}


def _fetch_live_symbols(symbols: list[str]) -> set[str]:
    from app.news import fetch_news_for_symbols

    news = fetch_news_for_symbols(symbols, days_back=0)
    live = set()
    for ann in news.get('announcements', []):
        subject = (ann.get('subject') or '').lower()
        headline = (ann.get('headline') or '').lower()
        if 'financial result' in subject or 'financial result' in headline or 'board meeting outcome' in subject or 'board meeting outcome' in headline:
            live.add(ann['symbol'])
    return live


def _reaction_summary(data: dict) -> str:
    reactions = data.get('reactions') or []
    if not reactions:
        return "No recent result reaction history yet."
    recent = reactions[:4]
    moves = ", ".join(f"{r['change_pct']:+.1f}%" for r in recent if r.get('change_pct') is not None)
    avg_move = data.get('avg_move')
    suffix = f" | avg abs move {avg_move:.1f}%" if isinstance(avg_move, (int, float)) else ""
    return f"Past reactions: {moves}{suffix}"


def _tone_summary(rows: list[dict]) -> str:
    if not rows:
        return ""
    tone = rows[0].get('tone')
    return f"\nConcall tone: {tone}" if tone else ""


def _reminder_message(symbol: str, meeting_date: str, history: dict, concalls: list[dict]) -> str:
    return (
        f"📅 *{symbol}* reports tomorrow ({meeting_date})\n"
        f"{_reaction_summary(history)}"
        f"{_tone_summary(concalls)}\n"
        f"Open scanner: https://scanbreakout.com/results"
    )


def _live_message(symbol: str, meeting_date: str, history: dict, concalls: list[dict]) -> str:
    return (
        f"⚡ *{symbol}* result appears to be out now ({meeting_date})\n"
        f"{_reaction_summary(history)}"
        f"{_tone_summary(concalls)}\n"
        f"Open result detail: https://scanbreakout.com/results"
    )


def _dedupe_key(email: str, symbol: str, meeting_date: str, alert_type: str) -> str:
    return f"{email}|{symbol}|{meeting_date}|{alert_type}"


def main():
    parser = argparse.ArgumentParser(description="Send watchlist result alerts")
    parser.add_argument("--mode", choices=["reminder", "live"], required=True)
    args = parser.parse_args()

    from app.alert_service_client import get_sent_dedupe_keys, get_subscribers, log_sent_alerts
    from app.telegram import send_direct_message

    subscribers = [s for s in get_subscribers() if s.get('symbols')]
    if not subscribers:
        logger.info("No Telegram-connected subscribers")
        return

    meeting_date = (date.today() + timedelta(days=1)).isoformat() if args.mode == "reminder" else date.today().isoformat()
    calendar = _fetch_calendar(meeting_date)
    if not calendar:
        logger.info("No result calendar entries for %s", meeting_date)
        return

    eligible_symbols = sorted(calendar.keys())
    live_symbols = _fetch_live_symbols(eligible_symbols) if args.mode == "live" else set(eligible_symbols)
    if not live_symbols:
        logger.info("No live result announcements detected for %s", meeting_date)
        return

    histories = _fetch_result_history(list(live_symbols))
    concalls = _fetch_concall(list(live_symbols))
    alert_type = "result_t_minus_1" if args.mode == "reminder" else "result_live"
    sent = get_sent_dedupe_keys(meeting_date=meeting_date, alert_type=alert_type)
    sent_events = []

    for sub in subscribers:
        prefs = sub.get('preferences') or {}
        if args.mode == "reminder" and not prefs.get('resultTMinus1', True):
            continue
        if args.mode == "live" and not prefs.get('resultLive', True):
            continue
        for symbol in sub.get('symbols', []):
            if symbol not in live_symbols:
                continue
            key = _dedupe_key(sub['email'], symbol, meeting_date, alert_type)
            if key in sent:
                continue
            history = histories.get(symbol, {})
            cg = concalls.get(symbol, [])
            text = _reminder_message(symbol, meeting_date, history, cg) if args.mode == "reminder" else _live_message(symbol, meeting_date, history, cg)
            if send_direct_message(sub['chatId'], text):
                sent_events.append({
                    "dedupeKey": key,
                    "email": sub['email'],
                    "symbol": symbol,
                    "meetingDate": meeting_date,
                    "alertType": alert_type,
                })
                logger.info("Sent %s alert to %s for %s", args.mode, sub['email'], symbol)

    log_sent_alerts(sent_events)
    logger.info("Done: %d alerts sent", len(sent_events))


if __name__ == "__main__":
    main()
