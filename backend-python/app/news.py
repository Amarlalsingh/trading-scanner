"""Fetch BSE corporate news, result calendar, and actions for watchlist stocks.

Uses the `bse` package (same author as EOD2) to get:
- Result calendar (upcoming quarterly result dates)
- Corporate announcements (filings, disclosures)
- Corporate actions (dividends, bonus, splits)
"""
import tempfile
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Optional

from bse import BSE

logger = logging.getLogger("news")

FILTERED_WORDS = (
    "trading window", "reg. 74 (5)", "book closure",
    "investor meet", "loss of share", "loss of certificate",
    "investor conference", "shares in physical",
)


def _is_blacklisted(subject: str) -> bool:
    s = subject.lower()
    return any(kw in s for kw in FILTERED_WORDS)


def fetch_news_for_symbols(symbols: List[str], days_back: int = 0) -> Dict:
    """Fetch result calendar, announcements, and actions for given symbols.

    Returns: {
        'results': [{'symbol': ..., 'meeting_date': ...}],
        'announcements': [{'symbol': ..., 'subject': ..., 'headline': ..., 'url': ...}],
        'actions': [{'symbol': ..., 'purpose': ..., 'ex_date': ...}],
    }
    """
    dt = datetime.now() - timedelta(days=days_back)

    with BSE(tempfile.gettempdir()) as bse:
        # Build symbol -> scrip code map
        code_map = {}  # code -> symbol
        for sym in symbols:
            try:
                code = bse.getScripCode(sym)
                if code:
                    code_map[str(code)] = sym.upper()
            except Exception:
                continue

        if not code_map:
            return {'results': [], 'announcements': [], 'actions': []}

        # Result calendar
        try:
            calendar = bse.resultCalendar()
        except Exception:
            calendar = []

        results = []
        for r in calendar:
            code = str(r.get('scrip_Code', ''))
            if code in code_map:
                results.append({
                    'symbol': code_map[code],
                    'company': r.get('Long_Name', ''),
                    'meeting_date': r.get('meeting_date', ''),
                })

        # Announcements
        announcements = []
        for code, sym in code_map.items():
            try:
                res = bse.announcements(from_date=dt, to_date=dt, scripcode=code)
                for ann in res.get('Table', []):
                    subject = ann.get('NEWSSUB', '')
                    if _is_blacklisted(subject):
                        continue
                    url = ''
                    if ann.get('ATTACHMENTNAME'):
                        url = f"https://www.bseindia.com/xml-data/corpfiling/AttachLive/{ann['ATTACHMENTNAME']}"
                    announcements.append({
                        'symbol': sym,
                        'category': ann.get('CATEGORYNAME', ''),
                        'subject': subject.strip()[:200],
                        'headline': ann.get('HEADLINE', '').replace('<br>', ' ')[:500],
                        'url': url,
                    })
            except Exception as e:
                logger.debug(f"Announcements failed for {sym}: {e}")

        # Corporate actions
        try:
            all_actions = bse.actions()
        except Exception:
            all_actions = []

        actions = []
        for act in all_actions:
            code = str(act.get('scrip_code', ''))
            if code in code_map:
                actions.append({
                    'symbol': code_map[code],
                    'purpose': act.get('Purpose', ''),
                    'ex_date': act.get('Ex_date', ''),
                })

    return {
        'results': results,
        'announcements': announcements,
        'actions': actions,
    }
