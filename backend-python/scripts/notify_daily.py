"""Daily notification dispatcher — Telegram + Twitter.

Called from daily_run.py after data pipeline completes.
Keeps all notification logic in one place, separate from data ingestion.
"""
import logging
import os

logger = logging.getLogger("notify_daily")


def send_all(today_signals: list, adjusted_data: dict, sb) -> None:
    """Send all daily notifications: Telegram alerts + Twitter posts.

    Args:
        today_signals: All signals detected today (from signals table)
        adjusted_data: Symbol → DataFrame map from ingest step (for chart generation)
        sb: Supabase client
    """
    # The Telegram channel is F&O-only now (scripts/fno_picks.py). These general posts (signal alerts,
    # Signal of the Day, market summary, result alerts) are off unless GENERAL_TELEGRAM=1.
    if os.getenv("GENERAL_TELEGRAM", "0") == "1":
        _send_telegram(today_signals, adjusted_data, sb)
    else:
        logger.info("Telegram: general signal posts are off (set GENERAL_TELEGRAM=1 to send)")
    _send_twitter(today_signals, sb)


# ── Telegram ──────────────────────────────────────────────────────────────────

def _send_telegram(today_signals: list, adjusted_data: dict, sb) -> None:
    """Send all Telegram notifications for the day."""
    from app.telegram import (
        send_market_summary,
        send_result_alerts,
        send_signal_alerts,
    )
    from app.market_utils import get_regime, fetch_breadth, fetch_nifty_change
    from datetime import date, timedelta

    today = date.today().isoformat()

    # 1. F&O picks are sent by scripts/fno_picks.py (daily_run step 7a).

    # 2. General signal alerts — top 5 by ml_score, then by confidence
    actionable = [
        s for s in today_signals
        if s.get('drawing', {}).get('status') in ('BREAKOUT', 'BREAKOUT_WEAK', '52W_BREAKOUT', 'ENTRY')
    ]
    # Rank by ml_score first, confidence second — send only top 5
    actionable.sort(key=lambda s: (s.get('ml_score', 0), s.get('confidence', 0)), reverse=True)
    actionable = actionable[:5]
    if actionable:
        send_signal_alerts(actionable)
        logger.info("Telegram: %d signal alerts sent (top 5 by ML score)", len(actionable))
        _send_chart_images(actionable, adjusted_data)
        _send_signal_of_the_day(actionable)

    # 3. Market summary
    try:
        breadth = fetch_breadth(sb)
        nifty_close, nifty_chg = fetch_nifty_change(sb)
        if breadth and nifty_close:
            regime, _ = get_regime(breadth)
            send_market_summary(breadth, regime, nifty_close, nifty_chg)
            logger.info("Telegram: market summary sent")
            _send_market_image(breadth, today_signals, nifty_close, nifty_chg, sb)
    except Exception:
        logger.exception("Telegram: market summary failed")

    # 4. Upcoming result alerts (next 2 days)
    try:
        cutoff = (date.today() + timedelta(days=2)).isoformat()
        r = sb.table('result_calendar').select('symbol, meeting_date') \
            .lte('meeting_date', cutoff).gte('meeting_date', today).execute()
        if r.data:
            send_result_alerts(r.data)
            logger.info("Telegram: %d result alerts sent", len(r.data))
    except Exception:
        logger.exception("Telegram: result alerts failed")


def _send_chart_images(actionable: list, adjusted_data: dict) -> None:
    """Send chart images for top 5 breakout signals."""
    try:
        from app.chart_image import generate_signal_chart, upload_chart_to_r2
        from app.telegram import send_signal_with_chart

        top = [
            s for s in actionable
            if s.get('drawing', {}).get('status') in ('BREAKOUT', 'BREAKOUT_WEAK', '52W_BREAKOUT')
        ][:5]

        for sig in top:
            sym = sig['symbol']
            if sym not in adjusted_data:
                continue
            png = generate_signal_chart(sym, sig, adjusted_data[sym].copy())
            if png:
                url = upload_chart_to_r2(png, sym, sig.get('pattern', 'signal'))
                if url:
                    send_signal_with_chart(sig, url)
                    logger.info("Telegram: chart sent for %s", sym)
    except Exception:
        logger.exception("Telegram: chart image sending failed")


def _send_signal_of_the_day(actionable: list) -> None:
    """Pin the highest-confidence breakout as Signal of the Day."""
    try:
        from app.telegram import send_signal_of_the_day

        breakouts = [
            s for s in actionable
            if s.get('drawing', {}).get('status') in ('BREAKOUT', '52W_BREAKOUT')
        ]
        if breakouts:
            best = max(breakouts, key=lambda s: s.get('confidence', 0))
            send_signal_of_the_day(best)
            logger.info("Telegram: Signal of the Day sent: %s", best['symbol'])
    except Exception:
        logger.exception("Telegram: Signal of the Day failed")


def _send_market_image(breadth: dict, today_signals: list, nifty_close: float, nifty_chg: float, sb) -> None:
    """Generate and send the daily market summary image."""
    try:
        from app.market_image import generate_market_summary, upload_market_summary
        from app.telegram import _send_photo

        sector_rows = sb.table('market_cache').select('data').not_.like('sector', '_%').execute()
        sector_data = [r['data'] for r in (sector_rows.data or [])]

        png = generate_market_summary(breadth, sector_data, today_signals, nifty_close, nifty_chg)
        if png:
            url = upload_market_summary(png)
            if url:
                _send_photo(url, "📊 Daily Market Summary — scanbreakout.com")
                logger.info("Telegram: market summary image sent")
    except Exception:
        logger.exception("Telegram: market summary image failed")


# ── Twitter ───────────────────────────────────────────────────────────────────

def _send_twitter(today_signals: list, sb) -> None:
    """Post daily breakout signals and market summary to Twitter/X."""
    try:
        from app.twitter import post_daily_signals, post_market_summary
        from app.market_utils import fetch_breadth, fetch_nifty_change

        post_daily_signals(today_signals)

        breadth = fetch_breadth(sb)
        _, nifty_chg = fetch_nifty_change(sb)
        if breadth:
            post_market_summary(breadth, nifty_chg)
    except Exception:
        logger.exception("Twitter: posting failed")
