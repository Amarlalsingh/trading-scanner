"""Telegram channel alerts for trading signals.

Env vars:
  TELEGRAM_BOT_TOKEN   - Bot token from @BotFather
  TELEGRAM_CHANNEL_ID  - Channel username (@ScanToTrade) or numeric ID
"""
import os
import logging
import httpx
import html
from typing import List, Dict

logger = logging.getLogger("telegram")

API = "https://api.telegram.org/bot{token}/{method}"


def _send(text: str, parse_mode: str = "Markdown") -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHANNEL_ID")
    if not token or not chat_id:
        logger.warning("Telegram not configured")
        return False
    try:
        r = httpx.post(
            API.format(token=token, method="sendMessage"),
            json={"chat_id": chat_id, "text": text[:4096], "parse_mode": parse_mode},
            timeout=10,
        )
        if r.status_code == 200 and r.json().get("ok"):
            return True
        logger.error("Telegram API: %s %s", r.status_code, r.text[:200])
        return False
    except Exception as e:
        logger.error("Telegram send failed: %s", e)
        return False


def send_direct_message(chat_id: str, text: str, parse_mode: str = "Markdown") -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token or not chat_id:
        logger.warning("Telegram direct message not configured")
        return False
    try:
        r = httpx.post(
            API.format(token=token, method="sendMessage"),
            json={"chat_id": chat_id, "text": text[:4096], "parse_mode": parse_mode},
            timeout=10,
        )
        if r.status_code == 200 and r.json().get("ok"):
            return True
        logger.error("Telegram DM API: %s %s", r.status_code, r.text[:200])
        return False
    except Exception as e:
        logger.error("Telegram DM failed: %s", e)
        return False


def _send_photo(photo_url: str, caption: str = "") -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHANNEL_ID")
    if not token or not chat_id:
        return False
    try:
        r = httpx.post(
            API.format(token=token, method="sendPhoto"),
            json={"chat_id": chat_id, "photo": photo_url, "caption": caption[:1024], "parse_mode": "Markdown"},
            timeout=15,
        )
        return r.status_code == 200 and r.json().get("ok", False)
    except Exception as e:
        logger.error("Telegram photo failed: %s", e)
        return False


def send_signal_alerts(signals: List[Dict]) -> bool:
    """Post actionable signals (BREAKOUT/RETEST/BREAKDOWN) to channel."""
    if not signals:
        return False

    # Group by status
    breakouts = [s for s in signals if s.get('status') in ('BREAKOUT', 'BREAKOUT_WEAK', '52W_BREAKOUT')]
    retests = [s for s in signals if s.get('status') == 'ENTRY']
    breakdowns = [s for s in signals if s.get('signal_type') == 'SELL' and s.get('status') in ('BREAKOUT', 'BREAKDOWN')]

    lines = ["🔔 *Daily Scan — Signals*\n"]

    if breakouts:
        lines.append("*🟢 BREAKOUTS*")
        for s in breakouts[:10]:
            conf = f"{s['confidence']:.0%}" if s.get('confidence') else ''
            rr = f"R:R {s['risk_reward']}" if s.get('risk_reward') else ''
            lines.append(
                f"  `{s['symbol']}` — {s['pattern']}\n"
                f"  Entry ₹{s.get('buy_price', '-')} → Target ₹{s.get('target_price', '-')} | SL ₹{s.get('stop_loss', '-')}"
                f"{f' | {rr}' if rr else ''}{f' | {conf}' if conf else ''}"
            )
        lines.append("")

    if retests:
        lines.append("*🔵 EMA RETESTS*")
        for s in retests[:10]:
            lines.append(f"  `{s['symbol']}` — {s['pattern']} | Entry ₹{s.get('buy_price', '-')}")
        lines.append("")

    if breakdowns:
        lines.append("*🔴 BREAKDOWNS*")
        for s in breakdowns[:10]:
            lines.append(f"  `{s['symbol']}` — {s['pattern']} | ₹{s.get('buy_price', '-')}")
        lines.append("")

    if len(lines) <= 1:
        return False

    return _send("\n".join(lines))


def send_market_summary(breadth: Dict, regime: str, nifty_close: float, nifty_change: float) -> bool:
    """Morning market regime + breadth summary."""
    hl = breadth.get('hl_ratio', 0)
    lines = [
        "📊 *Market Summary*\n",
        f"*Nifty 50:* {nifty_close:,.0f} ({nifty_change:+.2f}%)",
        f"*Regime:* {regime}",
        f"*Breadth:* {breadth.get('above_50_pct', 0)}% > 50 SMA | {breadth.get('above_200_pct', 0)}% > 200 SMA",
        f"*52W:* {breadth.get('new_52w_highs', 0)} highs / {breadth.get('new_52w_lows', 0)} lows (H/L {hl})",
        f"*A/D:* {breadth.get('advancing', 0)} advancing / {breadth.get('declining', 0)} declining",
    ]
    return _send("\n".join(lines))


def send_result_alerts(results: List[Dict]) -> bool:
    """Alert for stocks with results in next 2 days."""
    if not results:
        return False
    lines = ["📋 *Upcoming Results*\n"]
    for r in results[:15]:
        lines.append(f"  `{r['symbol']}` — {r.get('meeting_date', '?')}")
    return _send("\n".join(lines))


def send_derivatives_ready_table(signals: List[Dict]) -> bool:
    """Send a compact F&O ready-now table alongside other daily Telegram updates."""
    if not signals:
        return False

    rows = []
    for s in signals:
        drawing = s.get('drawing') or {}
        conf = s.get('confirmations') or {}
        pattern = str(s.get('pattern') or '')
        if not pattern.startswith('Surfer'):
            continue
        if s.get('signal_type') != 'BUY':
            continue
        ema_period = drawing.get('ema_period')
        status = drawing.get('status')
        stage2_weeks = int(conf.get('stage2_weeks') or 0)
        weeks_above_ema = int(drawing.get('weeks_above_ema') or 0)
        if ema_period not in (10, 20):
            continue
        if status not in ('ENTRY', 'NEAR_EMA'):
            continue
        if stage2_weeks <= 0 or weeks_above_ema <= 0:
            continue

        setup = f"{ema_period} EMA {'retest' if status == 'ENTRY' else 'rebound'}"
        rows.append({
            'symbol': str(s.get('symbol') or ''),
            'setup': setup,
            'stage2_weeks': stage2_weeks,
            'weeks_above_ema': weeks_above_ema,
            'status_rank': 0 if status == 'ENTRY' else 1,
            'ema_rank': 0 if ema_period == 10 else 1,
            'score': float(s.get('ml_score') or s.get('confidence') or 0),
        })

    if not rows:
        return False

    rows.sort(key=lambda r: (r['status_rank'], r['ema_rank'], -r['score'], r['symbol']))

    symbol_w = max(len('SYMBOL'), max(len(r['symbol']) for r in rows))
    setup_w = max(len('SETUP'), max(len(r['setup']) for r in rows))
    stage_w = len('STAGE 2')
    above_w = len('ABOVE EMA')

    header = f"{'SYMBOL':<{symbol_w}}  {'SETUP':<{setup_w}}  {'STAGE 2':<{stage_w}}  {'ABOVE EMA':<{above_w}}"
    row_lines = []
    for r in rows:
        row_lines.append(
            f"{r['symbol']:<{symbol_w}}  "
            f"{r['setup']:<{setup_w}}  "
            f"{str(r['stage2_weeks']) + 'w':<{stage_w}}  "
            f"{str(r['weeks_above_ema']) + 'w':<{above_w}}"
        )

    def _render(table_rows: List[str], hidden: int = 0) -> str:
        lines = [
            "🟢 <b>F&amp;O READY NOW</b>",
            "",
            "<pre>" + html.escape("\n".join([header, *table_rows])) + "</pre>",
        ]
        if hidden > 0:
            lines.append(f"+ {hidden} more not shown")
        return "\n".join(lines)

    message = _render(row_lines, 0)
    if len(message) <= 4096:
        return _send(message, parse_mode="HTML")

    visible_rows = list(row_lines)
    while visible_rows and len(_render(visible_rows, len(row_lines) - len(visible_rows))) > 4096:
        visible_rows.pop()

    if not visible_rows:
        return False

    hidden = len(row_lines) - len(visible_rows)
    return _send(_render(visible_rows, hidden), parse_mode="HTML")


def send_signal_with_chart(signal: Dict, chart_url: str) -> bool:
    """Send a single signal alert with chart image."""
    sig_type = signal.get('signal_type', '')
    emoji = "🟢" if sig_type == 'BUY' else "🔴"
    conf = f" | {signal['confidence']:.0%}" if signal.get('confidence') else ''
    rr = f" | R:R {signal['risk_reward']}" if signal.get('risk_reward') else ''
    caption = (
        f"{emoji} *{signal['symbol']}* — {signal['pattern']}\n"
        f"Entry ₹{signal.get('buy_price', '-')} → Target ₹{signal.get('target_price', '-')} | SL ₹{signal.get('stop_loss', '-')}"
        f"{rr}{conf}"
    )
    return _send_photo(chart_url, caption)


def send_signal_of_the_day(signal: Dict) -> bool:
    """Pin the highest-conviction signal as Signal of the Day."""
    sig_type = signal.get('signal_type', '')
    emoji = "🟢" if sig_type == 'BUY' else "🔴"
    conf = f"{signal['confidence']:.0%}" if signal.get('confidence') else '?'
    rr = signal.get('risk_reward', 0)
    status = signal.get('drawing', {}).get('status', '') if isinstance(signal.get('drawing'), dict) else ''

    lines = [
        "⭐ *SIGNAL OF THE DAY* ⭐\n",
        f"{emoji} *{signal['symbol']}* — {signal['pattern']}",
        f"Status: *{status.replace('_', ' ')}*" if status else "",
        f"",
        f"📍 Entry: ₹{signal.get('buy_price', '-')}",
        f"🎯 Target: ₹{signal.get('target_price', '-')}",
        f"🛑 Stop Loss: ₹{signal.get('stop_loss', '-')}",
        f"📊 R:R {rr} | Confidence {conf}",
        f"",
        f"_Open scanner for chart: scanbreakout.com/scan?symbol={signal['symbol']}_",
    ]
    return _send("\n".join(l for l in lines if l is not None))


def send_weekly_digest(stats: Dict) -> bool:
    """Saturday morning weekly summary."""
    lines = [
        "📊 *Weekly Digest*\n",
        f"*Signals this week:* {stats.get('total', 0)}",
        f"*Breakouts:* {stats.get('breakouts', 0)}",
        f"*Breakdowns:* {stats.get('breakdowns', 0)}",
    ]

    if stats.get('resolved'):
        r = stats['resolved']
        lines.append(f"\n*Resolved this week:*")
        lines.append(f"  ✅ {r.get('wins', 0)} hit target")
        lines.append(f"  ❌ {r.get('losses', 0)} stopped out")
        if r.get('wins') or r.get('losses'):
            total = r['wins'] + r['losses']
            wr = round(r['wins'] / total * 100) if total else 0
            lines.append(f"  Win rate: *{wr}%*")

    if stats.get('best'):
        b = stats['best']
        lines.append(f"\n🏆 *Best signal:* {b['symbol']} {b['pattern']} ({b['return']}%)")

    if stats.get('regime'):
        lines.append(f"\n*Market regime:* {stats['regime']}")

    lines.append(f"\n_Join @ScanToTrade for daily alerts_")
    return _send("\n".join(lines))
