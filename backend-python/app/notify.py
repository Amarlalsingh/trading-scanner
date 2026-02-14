"""WhatsApp notification via Meta Cloud API.

Setup:
1. Create a Meta Developer account: https://developers.facebook.com
2. Create a WhatsApp Business app
3. Get WHATSAPP_TOKEN and WHATSAPP_PHONE_ID from the dashboard
4. Add your phone number as a test recipient

Env vars:
  WHATSAPP_TOKEN       - Permanent access token
  WHATSAPP_PHONE_ID    - Phone number ID from Meta dashboard
  WHATSAPP_TO          - Recipient phone number (with country code, e.g. 919876543210)
"""
import os
import logging
import httpx
from typing import List, Dict, Optional

logger = logging.getLogger("whatsapp")

API_URL = "https://graph.facebook.com/v21.0"


def _get_config():
    token = os.getenv("WHATSAPP_TOKEN")
    phone_id = os.getenv("WHATSAPP_PHONE_ID")
    to = os.getenv("WHATSAPP_TO")
    if not all([token, phone_id, to]):
        return None
    return {"token": token, "phone_id": phone_id, "to": to}


def send_whatsapp_message(text: str) -> bool:
    """Send a text message via WhatsApp Cloud API."""
    cfg = _get_config()
    if not cfg:
        logger.warning("WhatsApp not configured (missing WHATSAPP_TOKEN/PHONE_ID/TO)")
        return False

    try:
        r = httpx.post(
            f"{API_URL}/{cfg['phone_id']}/messages",
            headers={"Authorization": f"Bearer {cfg['token']}", "Content-Type": "application/json"},
            json={
                "messaging_product": "whatsapp",
                "to": cfg["to"],
                "type": "text",
                "text": {"body": text[:4096]},
            },
            timeout=10,
        )
        if r.status_code == 200:
            logger.info("WhatsApp message sent")
            return True
        logger.error(f"WhatsApp API error: {r.status_code} {r.text}")
        return False
    except Exception as e:
        logger.error(f"WhatsApp send failed: {e}")
        return False


def format_signals_message(signals: List[Dict]) -> str:
    """Format detected signals into a WhatsApp-friendly message."""
    if not signals:
        return ""
    lines = ["📈 *Trading Scanner Signals*\n"]
    for s in signals[:20]:
        emoji = "🟢" if s.get("signal_type") == "BUY" else "🔴"
        conf = s.get("confidence", 0)
        lines.append(
            f"{emoji} *{s['symbol']}* — {s['pattern']}\n"
            f"   Entry ₹{s.get('buy_price', '-')} | SL ₹{s.get('stop_loss', '-')} | Target ₹{s.get('target_price', '-')}\n"
            f"   R:R {s.get('risk_reward', '-')} | Confidence {conf:.0%}"
        )
    return "\n".join(lines)


def format_results_message(results: List[Dict]) -> str:
    """Format upcoming result dates into a WhatsApp message."""
    if not results:
        return ""
    lines = ["📊 *Upcoming Results*\n"]
    for r in results:
        lines.append(f"• *{r['symbol']}* — {r['meeting_date']}")
    return "\n".join(lines)


def format_news_message(announcements: List[Dict], actions: List[Dict]) -> str:
    """Format announcements and actions."""
    lines = []
    if announcements:
        lines.append("📰 *Announcements*\n")
        for a in announcements[:10]:
            lines.append(f"• *{a['symbol']}* [{a['category']}]\n  {a['subject']}")
    if actions:
        lines.append("\n💰 *Corporate Actions*\n")
        for a in actions:
            lines.append(f"• *{a['symbol']}* — {a['purpose']} (Ex: {a['ex_date']})")
    return "\n".join(lines) if lines else ""


def send_daily_digest(signals: List[Dict], news: Dict) -> bool:
    """Send a combined daily digest via WhatsApp."""
    parts = []

    sig_msg = format_signals_message(signals)
    if sig_msg:
        parts.append(sig_msg)

    res_msg = format_results_message(news.get("results", []))
    if res_msg:
        parts.append(res_msg)

    news_msg = format_news_message(news.get("announcements", []), news.get("actions", []))
    if news_msg:
        parts.append(news_msg)

    if not parts:
        return False

    message = "\n\n".join(parts)
    return send_whatsapp_message(message)
