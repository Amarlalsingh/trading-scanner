"""Client for the Cloudflare alerts service."""
import os
from typing import Any, Dict, List

import httpx


def _base_url() -> str:
    url = (os.getenv("ALERTS_SERVICE_URL") or "").rstrip("/")
    if not url:
        raise ValueError("ALERTS_SERVICE_URL must be set")
    return url


def _headers() -> Dict[str, str]:
    token = os.getenv("INTERNAL_ALERTS_TOKEN") or ""
    if not token:
        raise ValueError("INTERNAL_ALERTS_TOKEN must be set")
    return {"x-internal-alerts-token": token}


def get_subscribers() -> List[Dict[str, Any]]:
    res = httpx.get(f"{_base_url()}/internal/subscribers", headers=_headers(), timeout=20)
    res.raise_for_status()
    return res.json().get("subscribers", [])


def get_sent_dedupe_keys(meeting_date: str | None = None, alert_type: str | None = None) -> set[str]:
    params: Dict[str, str] = {}
    if meeting_date:
        params["meeting_date"] = meeting_date
    if alert_type:
        params["alert_type"] = alert_type
    res = httpx.get(f"{_base_url()}/internal/alerts/logs", headers=_headers(), params=params, timeout=20)
    res.raise_for_status()
    return set(res.json().get("dedupeKeys", []))


def log_sent_alerts(events: List[Dict[str, Any]]) -> None:
    if not events:
        return
    res = httpx.post(
        f"{_base_url()}/internal/alerts/logs",
        headers=_headers(),
        json={"events": events},
        timeout=20,
    )
    res.raise_for_status()
