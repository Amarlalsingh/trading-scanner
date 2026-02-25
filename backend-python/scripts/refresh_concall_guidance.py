#!/usr/bin/env python3
"""Extract concall guidance using Gemini Flash from BSE transcript PDFs.

Flow:
1. Scrape Screener.in for concall PDF links (BSE filings)
2. Download PDF → send to Gemini 2.5 Flash Lite → extract structured guidance
3. Store in concall_guidance table (symbol + quarter PK)

Runs after result_history refresh. Only processes new quarters not already stored.
"""
import base64
import json
import logging
import os
import sys
import time

import httpx
from bs4 import BeautifulSoup

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("concall")

GEMINI_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = "gemini-2.5-flash-lite"
GEMINI_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"

EXTRACT_PROMPT = '''Analyze this earnings call transcript. Return ONLY valid JSON (no markdown fences):
{
  "quarter": "Q3 FY26",
  "guidance": [
    {"metric": "Revenue Growth", "target": "15-18%", "timeframe": "FY26"}
  ],
  "actuals": [
    {"metric": "Revenue", "value": "₹X Cr", "yoy_change": "+12%"}
  ],
  "prev_guidance_met": [
    {"metric": "Revenue Growth", "guided": "15%", "actual": "18%", "verdict": "beat"}
  ],
  "key_highlights": ["one line each, max 5"],
  "risks": ["one line each, max 3"],
  "tone": "confident",
  "tone_reasoning": "why this tone"
}
Rules:
- guidance: forward-looking targets with SPECIFIC NUMBERS only. Max 5. Skip vague statements.
- actuals: ONLY the 5 most important: Revenue, Profit/PAT, EBITDA/Operating Profit, Margins (OPM/EBITDA%), and one key business metric. Nothing else.
- prev_guidance_met: if management mentions whether they met/beat/missed their OWN previous guidance, capture it. verdict = "beat"/"met"/"missed". Skip if not discussed.
- tone: judge by SUBSTANCE not words:
  * "confident" = raising guidance, beating previous targets, giving specific forward numbers
  * "cautious" = lowering/maintaining guidance, hedging, wide ranges, emphasizing risks
  * "defensive" = blaming external factors, avoiding Q&A answers, deflecting margin questions
  * "neutral" = standard reporting, no strong signals either way
  Most concalls should be "neutral". Truly confident or cautious is rare.
- tone_reasoning: one sentence explaining why
- Be concise. Return valid JSON only.'''


def get_concall_links(symbol: str, client: httpx.Client) -> list[dict]:
    """Scrape Screener.in for concall transcript PDF links."""
    for suffix in ['/consolidated/', '/']:
        url = f"https://www.screener.in/company/{symbol}{suffix}"
        try:
            r = client.get(url, follow_redirects=True)
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, 'html.parser')
            concall_div = soup.find('div', class_='concalls')
            if not concall_div:
                continue

            links = []
            # Each concall entry has a date header and links
            for item in concall_div.find_all('div', class_='concall-card') or concall_div.find_all('li') or [concall_div]:
                transcript_link = None
                for a in item.find_all('a'):
                    title = (a.get('title') or a.get_text(strip=True)).lower()
                    href = a.get('href', '')
                    if ('transcript' in title or 'concall' in title) and href.endswith('.pdf'):
                        transcript_link = href
                        break
                if transcript_link:
                    # Try to extract quarter from nearby text
                    text = item.get_text(' ', strip=True)[:100]
                    links.append({'url': transcript_link, 'context': text})

            # Fallback: just find all transcript PDFs
            if not links:
                for a in concall_div.find_all('a'):
                    title = (a.get('title') or '').lower()
                    href = a.get('href', '')
                    if 'transcript' in title and href.endswith('.pdf'):
                        links.append({'url': href, 'context': title})

            return links[:4]  # last 4 quarters max
        except Exception:
            continue
    return []


def extract_guidance(pdf_url: str, client: httpx.Client) -> dict | None:
    """Download PDF and extract guidance using Gemini."""
    if not GEMINI_KEY:
        return None

    # Download PDF
    try:
        r = client.get(pdf_url, timeout=30, follow_redirects=True)
        if r.status_code != 200 or len(r.content) < 1000:
            return None
        if len(r.content) > 5_000_000:  # skip >5MB PDFs
            logger.warning("PDF too large: %d bytes", len(r.content))
            return None
    except Exception:
        return None

    pdf_b64 = base64.b64encode(r.content).decode()

    # Call Gemini with retry
    try:
        resp = None
        for attempt in range(3):
            resp = httpx.post(
                f"{GEMINI_URL}?key={GEMINI_KEY}",
                json={
                    'contents': [{'parts': [
                        {'inline_data': {'mime_type': 'application/pdf', 'data': pdf_b64}},
                        {'text': EXTRACT_PROMPT}
                    ]}],
                    'generationConfig': {'temperature': 0.1, 'maxOutputTokens': 2000}
                },
                timeout=90
            )
            if resp.status_code != 429:
                break
            wait = 30 * (attempt + 1)
            logger.warning("Gemini rate limited, retry %d/3 in %ds", attempt + 1, wait)
            time.sleep(wait)

        if not resp or resp.status_code == 429:
            return 'RATE_LIMITED'
        if resp.status_code != 200:
            logger.warning("Gemini error %d: %s", resp.status_code, resp.text[:200])
            return None

        text = resp.json()['candidates'][0]['content']['parts'][0]['text'].strip()
        if text.startswith('```'):
            text = text.split('\n', 1)[1]
        if text.endswith('```'):
            text = text.rsplit('```', 1)[0]
        import re
        text = re.sub(r',\s*([}\]])', r'\1', text.strip())
        return json.loads(text)
    except (json.JSONDecodeError, KeyError, IndexError) as e:
        logger.warning("Failed to parse Gemini response: %s", e)
        return None


def main():
    from app.supabase_client import get_supabase_client

    if not GEMINI_KEY:
        logger.info("GEMINI_API_KEY not set, skipping concall extraction")
        return

    sb = get_supabase_client()

    # Get symbols: watchlist + upcoming results
    symbols = set()
    wl = sb.table('watchlist').select('symbol').execute()
    if wl.data:
        symbols.update(r['symbol'] for r in wl.data)
    cal = sb.table('result_calendar').select('symbol').execute()
    if cal.data:
        symbols.update(r['symbol'] for r in cal.data)

    # Check what's already processed — skip symbols with any recent data
    existing_symbols = set()
    try:
        r = sb.table('concall_guidance').select('symbol, quarter').execute()
        existing_symbols = {row['symbol'] for row in (r.data or [])}
    except Exception:
        pass

    to_process = sorted(symbols - existing_symbols)
    logger.info("Processing concalls: %d symbols total, %d already done, %d to process",
                len(symbols), len(existing_symbols), len(to_process))

    client = httpx.Client(headers={'User-Agent': 'Mozilla/5.0'}, timeout=30)
    processed = 0

    for symbol in to_process:
        try:
            links = get_concall_links(symbol, client)
            if not links:
                continue

            link = links[0]
            guidance = extract_guidance(link['url'], client)
            if guidance == 'RATE_LIMITED':
                logger.info("Rate limited — sleeping 90s then continuing")
                time.sleep(90)
                guidance = extract_guidance(link['url'], client)
                if guidance == 'RATE_LIMITED':
                    logger.info("Still rate limited — sleeping 3min")
                    time.sleep(180)
                    guidance = extract_guidance(link['url'], client)
            if guidance == 'RATE_LIMITED' or not guidance:
                continue

            quarter = guidance.get('quarter', 'Unknown')

            sb.table('concall_guidance').upsert({
                'symbol': symbol,
                'quarter': quarter,
                'transcript_url': link['url'],
                'guidance': guidance.get('guidance', []),
                'actuals': guidance.get('actuals', []),
                'highlights': guidance.get('key_highlights', []),
                'risks': guidance.get('risks', []),
                'tone': guidance.get('tone', 'neutral'),
                'tone_reasoning': guidance.get('tone_reasoning', ''),
                'prev_guidance_met': guidance.get('prev_guidance_met', []),
            }, on_conflict='symbol,quarter').execute()

            processed += 1
            logger.info("%s %s: %d guidance, %d actuals, tone=%s",
                        symbol, quarter,
                        len(guidance.get('guidance', [])),
                        len(guidance.get('actuals_mentioned', [])),
                        guidance.get('tone'))

            time.sleep(2)  # Rate limit: Gemini + Screener

        except Exception:
            logger.exception("Failed: %s", symbol)

    logger.info("Done: %d new concalls processed", processed)


if __name__ == "__main__":
    main()
