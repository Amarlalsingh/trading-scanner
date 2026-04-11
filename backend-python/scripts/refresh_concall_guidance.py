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
import re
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
GEMINI_MODELS = [
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash",
]
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

GROQ_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = "llama-3.3-70b-versatile"
GROQ_BASE = "https://api.groq.com/openai/v1/chat/completions"

EXTRACT_PROMPT = '''Analyze this earnings call transcript. Return ONLY valid JSON matching this EXACT schema (no markdown, no extra fields):
{
  "quarter": "Q3 FY26",
  "company_summary": "What this company does, where it is strong, and the one-sentence competitive edge",
  "guidance": [
    {"metric": "Revenue Growth", "target": "15-18%", "timeframe": "FY26"}
  ],
  "actuals": [
    {"metric": "Revenue", "value": "₹1,234 Cr", "yoy_change": "+12%"}
  ],
  "prev_guidance_met": [
    {"metric": "Revenue Growth", "guided": "15%", "actual": "18%", "verdict": "beat"}
  ],
  "growth_drivers": [
    {"driver": "New plant commissioning in Q4", "category": "capex", "impact": "high"},
    {"driver": "Shifting to premium product mix", "category": "margin_expansion", "impact": "medium"}
  ],
  "market_position": {
    "gaining_share": true,
    "evidence": "Market share increased from 12% to 15% in cables segment",
    "competitive_moat": "Distribution network of 4,500+ dealers"
  },
  "capex_cycle": {
    "total_capex": "₹1,500 Cr over 2 years",
    "utilization_current": "75%",
    "utilization_target": "90% by FY27",
    "new_capacity_online": "Q4 FY26"
  },
  "highlights": ["one line each, max 5"],
  "risks": ["one line each, max 3"],
  "analyst_concerns": ["one line each, max 3"],
  "key_quote": "single most important verbatim sentence from management",
  "tone": "confident",
  "tone_reasoning": "one sentence"
}
STRICT RULES:
- Use EXACTLY these field names. No variations.
- company_summary: mandatory unless the transcript is unusable. Write 1-2 crisp sentences in plain English. Cover business model, main segment/product, and moat or market position. No hype.
- guidance: forward-looking targets with SPECIFIC NUMBERS only. Max 5. Skip vague statements. ALWAYS express as growth % (e.g. "15-18%") not absolute numbers (e.g. "₹33,000 Cr"). If management gives absolute targets, calculate the implied growth % from previous year base.
- actuals: ONLY 5 most important metrics: Revenue, PAT/Profit, EBITDA/Operating Profit, Margin %, one key business KPI.
- actuals.yoy_change: format as "+12%" or "-3%" or "stable". Empty string if unknown.
- prev_guidance_met: only if management explicitly discusses meeting/missing their own previous guidance. verdict must be "beat", "met", or "missed".
- growth_drivers: CRITICAL — what will drive FUTURE growth? Max 5. category must be one of: "capex", "margin_expansion", "market_share", "new_product", "geographic_expansion", "utilization", "pricing_power", "operating_leverage". impact: "high", "medium", "low".
- market_position: Is the company gaining or losing market share? Include specific evidence (% share, rank, competitive advantage). Set gaining_share to null if unclear.
- capex_cycle: Current and planned capital expenditure. What capacity is being built? When does it come online? What is current utilization? Set fields to null if not discussed.
- analyst_concerns: topics that multiple analysts asked about. Empty array if no clear pattern.
- key_quote: the single most actionable/important verbatim sentence from management. Must be a direct quote.
- tone: "confident" | "cautious" | "defensive" | "neutral". Most should be "neutral".
- tone_reasoning: explain the tone using evidence from guidance, demand, margins, or commentary. Mention if guidance improved, weakened, or was withdrawn.
- highlights: arrays of strings (not objects). Focus on "what matters": what improved, what weakened, what changed vs prior commentary, and near-term triggers. Avoid generic praise.
- risks: arrays of strings (not objects). Must be specific risks or weak spots management/analysts discussed, not boilerplate.
- Return ONLY the JSON object. No explanation, no markdown.'''


def get_concall_links(symbol: str, client: httpx.Client) -> list[dict]:
    """Scrape Screener.in for concall transcript PDF links."""
    def parse_quarter(text: str) -> str | None:
        s = (text or '').upper()
        m = re.search(r'Q([1-4])\s*FY\s*([0-9]{2,4})', s)
        if m:
            fy = m.group(2)
            fy = fy[-2:] if len(fy) == 4 else fy
            return f"Q{m.group(1)} FY{fy}"
        m = re.search(r'(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\s+([0-9]{4})', s)
        if not m:
            return None
        month = m.group(1)
        year = int(m.group(2))
        if month in ('APR', 'MAY', 'JUN'):
            return f"Q1 FY{str(year + 1)[-2:]}"
        if month in ('JUL', 'AUG', 'SEP'):
            return f"Q2 FY{str(year + 1)[-2:]}"
        if month in ('OCT', 'NOV', 'DEC'):
            return f"Q3 FY{str(year + 1)[-2:]}"
        return f"Q4 FY{str(year)[-2:]}"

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
                    links.append({'url': transcript_link, 'context': text, 'quarter': parse_quarter(text)})

            # Fallback: just find all transcript PDFs
            if not links:
                for a in concall_div.find_all('a'):
                    title = (a.get('title') or '').lower()
                    href = a.get('href', '')
                    if 'transcript' in title and href.endswith('.pdf'):
                        links.append({'url': href, 'context': title, 'quarter': parse_quarter(title)})

            deduped = []
            seen = set()
            for link in links:
                key = link.get('quarter') or link['url']
                if key in seen:
                    continue
                seen.add(key)
                deduped.append(link)
            return deduped[:10]
        except Exception:
            continue
    return []


def extract_guidance(pdf_url: str, client: httpx.Client) -> dict | None:
    """Download PDF, extract text locally, then analyze with Gemini."""
    if not GEMINI_KEY:
        return None

    # Download PDF
    try:
        r = client.get(pdf_url, timeout=30, follow_redirects=True)
        if r.status_code != 200 or len(r.content) < 1000:
            return None
        if len(r.content) > 15_000_000:
            logger.warning("PDF too large: %d bytes", len(r.content))
            return None
    except Exception:
        return None

    # Extract text locally using pymupdf (much faster than sending PDF to Gemini)
    try:
        import pymupdf
        doc = pymupdf.open(stream=r.content, filetype="pdf")
        text = "\n".join(page.get_text() for page in doc)
        doc.close()
        if len(text) < 200:
            logger.warning("PDF text too short (%d chars), skipping", len(text))
            return None
        # Truncate to ~60k chars to stay within Gemini context limits
        # Q&A section is critical — it's where analysts probe weak spots
        if len(text) > 60000:
            text = text[:60000]
        logger.info("Extracted %d chars from PDF", len(text))
    except Exception as e:
        logger.warning("PDF text extraction failed: %s — falling back to PDF upload", e)
        # Fallback: send PDF as base64 (slower but works)
        text = None

    # Call Gemini — send text (fast) or PDF (fallback)
    try:
        resp = None
        for model in GEMINI_MODELS:
            url = f"{GEMINI_BASE}/{model}:generateContent?key={GEMINI_KEY}"
            if text:
                payload = {
                    'contents': [{'parts': [
                        {'text': f"EARNINGS CALL TRANSCRIPT:\n\n{text}\n\n---\n\n{EXTRACT_PROMPT}"}
                    ]}],
                    'generationConfig': {'temperature': 0.1, 'maxOutputTokens': 2000}
                }
            else:
                pdf_b64 = base64.b64encode(r.content).decode()
                payload = {
                    'contents': [{'parts': [
                        {'inline_data': {'mime_type': 'application/pdf', 'data': pdf_b64}},
                        {'text': EXTRACT_PROMPT}
                    ]}],
                    'generationConfig': {'temperature': 0.1, 'maxOutputTokens': 2000}
                }
            for attempt in range(2):
                resp = httpx.post(url, json=payload, timeout=90)
                if resp.status_code != 429:
                    break
                wait = 30 * (attempt + 1)
                logger.warning("%s rate limited, retry %d/2 in %ds", model, attempt + 1, wait)
                time.sleep(wait)
            if resp and resp.status_code != 429:
                logger.info("Using %s", model)
                break
            logger.info("%s exhausted, trying next model", model)

        if not resp or resp.status_code == 429:
            # Try Groq as fallback
            if GROQ_KEY and text:
                logger.info("Gemini exhausted, trying Groq %s", GROQ_MODEL)
                try:
                    resp = httpx.post(GROQ_BASE, headers={
                        'Authorization': f'Bearer {GROQ_KEY}',
                        'Content-Type': 'application/json',
                    }, json={
                        'model': GROQ_MODEL,
                        'messages': [{'role': 'user', 'content': f"EARNINGS CALL TRANSCRIPT:\n\n{text}\n\n---\n\n{EXTRACT_PROMPT}"}],
                        'temperature': 0.1,
                        'max_tokens': 2000,
                    }, timeout=90)
                    if resp.status_code == 200:
                        logger_text = resp.json()['choices'][0]['message']['content'].strip()
                        if logger_text.startswith('```'):
                            logger_text = logger_text.split('\n', 1)[1]
                        if logger_text.endswith('```'):
                            logger_text = logger_text.rsplit('```', 1)[0]
                        import re
                        logger_text = re.sub(r',\s*([}\]])', r'\1', logger_text.strip())
                        logger.info("Using Groq %s", GROQ_MODEL)
                        return json.loads(logger_text)
                    elif resp.status_code == 429:
                        logger.warning("Groq also rate limited")
                    else:
                        logger.warning("Groq error %d: %s", resp.status_code, resp.text[:200])
                except Exception as e:
                    logger.warning("Groq failed: %s", e)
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


def _normalize_concall(data: dict) -> dict:
    """Enforce strict schema — fixes inconsistent LLM output."""
    def clean_list(val, keys):
        """Ensure list of dicts with required keys."""
        if not isinstance(val, list):
            return []
        result = []
        for item in val:
            if not isinstance(item, dict):
                continue
            # Keep only items that have at least the first required key
            if keys[0] in item:
                result.append({k: str(item.get(k, '')) for k in keys})
        return result

    def clean_dict(val, defaults):
        """Ensure dict with default values."""
        if not isinstance(val, dict):
            return defaults
        return {k: val.get(k, v) for k, v in defaults.items()}

    return {
        'quarter': str(data.get('quarter') or ''),
        'tone': str(data.get('tone') or 'neutral').lower(),
        'tone_reasoning': str(data.get('tone_reasoning') or ''),
        'key_quote': str(data.get('key_quote') or ''),
        'company_summary': str(data.get('company_summary') or ''),
        'guidance': clean_list(data.get('guidance', []), ['metric', 'target', 'timeframe']),
        'actuals': clean_list(data.get('actuals', []), ['metric', 'value', 'yoy_change']),
        'prev_guidance_met': clean_list(data.get('prev_guidance_met', []), ['metric', 'guided', 'actual', 'verdict']),
        'growth_drivers': clean_list(data.get('growth_drivers', []), ['driver', 'category', 'impact']),
        'market_position': clean_dict(data.get('market_position'), {'gaining_share': None, 'evidence': '', 'competitive_moat': ''}),
        'capex_cycle': clean_dict(data.get('capex_cycle'), {'total_capex': None, 'utilization_current': None, 'utilization_target': None, 'new_capacity_online': None}),
        'highlights': [str(h) for h in (data.get('key_highlights') or data.get('highlights') or []) if h][:5],
        'risks': [str(r) for r in (data.get('risks') or []) if r][:3],
        'analyst_concerns': [str(c) for c in (data.get('analyst_concerns') or []) if c][:3],
    }


def _is_recent_quarter(quarter: str, max_age_quarters: int = 2) -> bool:
    """Check if quarter like 'Q3 FY26' is within last N quarters of today."""
    import re
    from datetime import datetime
    m = re.match(r'Q(\d)\s*FY(\d{2,4})', quarter or '')
    if not m:
        return False
    q, fy = int(m.group(1)), int(m.group(2))
    if fy < 100:
        fy += 2000
    # FY quarter end months: Q1=Jun, Q2=Sep, Q3=Dec, Q4=Mar
    # Convert to sequential: FY * 4 + q
    q_seq = fy * 4 + q
    now = datetime.now()
    month = now.month
    # Current FY quarter: Apr-Jun=Q1, Jul-Sep=Q2, Oct-Dec=Q3, Jan-Mar=Q4
    if month <= 3:
        cur_fy, cur_q = now.year, 4
    else:
        cur_fy = now.year + 1
        cur_q = (month - 4) // 3 + 1
    cur_seq = cur_fy * 4 + cur_q
    return (cur_seq - q_seq) <= max_age_quarters


def _notify_concall(symbol: str, quarter: str, guidance: dict, prev_guidance: dict | None = None):
    """Send Telegram alert when a concall is analyzed."""
    if not _is_recent_quarter(quarter):
        logger.info("  Skipping notification for old quarter %s %s", symbol, quarter)
        return
    try:
        from app.telegram import _send
        import re
        tone = guidance.get('tone', 'neutral')
        tone_emoji = '🟢' if tone == 'confident' else '🟡' if tone == 'cautious' else '🔴' if tone == 'defensive' else '⚪'

        lines = [f"{tone_emoji} *{symbol}* — {quarter} Concall"]

        # Guidance with trajectory comparison
        def _parse_pct(text):
            nums = re.findall(r'[\d.]+', str(text))
            vals = [float(n) for n in nums if float(n) < 200]
            return sum(vals) / len(vals) if vals else None

        for g in (guidance.get('guidance') or [])[:2]:
            line = f"Guidance: *{g['target']}* {g['metric']} ({g['timeframe']})"
            # Compare with previous quarter's guidance
            if prev_guidance:
                prev_g = next((pg for pg in (prev_guidance.get('guidance') or [])
                              if pg['metric'].lower() == g['metric'].lower()), None)
                if prev_g:
                    curr_val = _parse_pct(g['target'])
                    prev_val = _parse_pct(prev_g['target'])
                    if curr_val and prev_val:
                        if curr_val > prev_val + 2:
                            line += f" ↑ _(was {prev_g['target']})_"
                        elif curr_val < prev_val - 2:
                            line += f" ↓ _(was {prev_g['target']})_"
            lines.append(line)

        # Key actuals
        for a in (guidance.get('actuals') or [])[:3]:
            yoy = f" {a['yoy_change']}" if a.get('yoy_change') and a['yoy_change'] not in ('N/A', 'None', '') else ''
            lines.append(f"{a['metric']}: {a['value']}{yoy}")

        # Key quote
        if guidance.get('key_quote'):
            lines.append(f"_{guidance['key_quote'][:100]}_")

        _send('\n'.join(lines))
    except Exception as e:
        logger.warning("Telegram notify failed: %s", e)


def main():
    from app.supabase_client import get_supabase_client

    if not GEMINI_KEY:
        logger.info("GEMINI_API_KEY not set, skipping concall extraction")
        return

    sb = get_supabase_client()

    # Get symbols: portfolio (priority) + watchlist + upcoming results + all tracked stocks
    symbols = set()
    priority_symbols = set()

    # Portfolio stocks first (highest priority)
    pf = sb.table('market_cache').select('data').eq('sector', '_portfolio').limit(1).execute()
    if pf.data:
        for cat in ('increase', 'new', 'hold', 'trim', 'eliminate'):
            for s in pf.data[0]['data'].get(cat, []):
                priority_symbols.add(s['symbol'])

    wl = sb.table('watchlist').select('symbol').execute()
    if wl.data:
        priority_symbols.update(r['symbol'] for r in wl.data)
    cal = sb.table('result_calendar').select('symbol, meeting_date').execute()
    if cal.data:
        from datetime import datetime, timedelta
        today = datetime.now().strftime('%Y-%m-%d')
        week_ago = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')
        # Stocks that reported in last 7 days — highest priority (fresh concalls)
        just_reported = [r['symbol'] for r in cal.data if week_ago <= r.get('meeting_date', '') <= today]
        priority_symbols.update(just_reported)
        # Put just-reported stocks at the very front
        priority_symbols.update(r['symbol'] for r in cal.data)

    # All tracked stocks (broader coverage for investor screening)
    prices = sb.table('prices').select('symbol').execute()
    if prices.data:
        symbols.update(r['symbol'] for r in prices.data)

    symbols.update(priority_symbols)

    # Check what's already processed — skip specific transcript URLs
    existing_urls: set[str] = set()
    existing_quarters: set[tuple] = set()
    try:
        r = sb.table('concall_guidance').select('symbol, quarter, transcript_url').execute()
        for row in (r.data or []):
            existing_quarters.add((row['symbol'], row['quarter']))
            if row.get('transcript_url'):
                existing_urls.add(row['transcript_url'])
    except Exception:
        pass

    # Priority: just-reported first, then portfolio/watchlist, then rest
    just_reported_set = set(just_reported) if cal.data else set()
    to_process = sorted(just_reported_set) + sorted(priority_symbols - just_reported_set) + sorted(symbols - priority_symbols)
    logger.info("Processing concalls: %d just reported + %d priority + %d others, %d already done",
                len(just_reported_set), len(priority_symbols - just_reported_set), len(symbols - priority_symbols), len(existing_quarters))

    client = httpx.Client(headers={'User-Agent': 'Mozilla/5.0'}, timeout=30)
    processed = 0
    rate_limit_hits = 0
    notified_symbols: set[str] = set()

    # Build last-processed date and quarter count per symbol for smart skip
    latest_concall_date: dict = {}
    quarters_per_symbol: dict = {}
    for row in (r.data or []):
        sym = row['symbol']
        # Use transcript_url presence as proxy for "fully processed"
        if row.get('transcript_url'):
            latest_concall_date[sym] = max(latest_concall_date.get(sym, ''), row.get('quarter', ''))
            quarters_per_symbol[sym] = quarters_per_symbol.get(sym, 0) + 1

    for symbol in to_process:
        try:
            # Only revisit processed symbols when a fresh result likely implies a new transcript.
            has_concalls = symbol in latest_concall_date
            has_new_result = symbol in just_reported_set
            if has_concalls and not has_new_result:
                continue

            links = get_concall_links(symbol, client)
            if not links:
                continue

            new_links = [
                l for l in links[:10]
                if l['url'] not in existing_urls
                and not (l.get('quarter') and (symbol, l['quarter']) in existing_quarters)
            ]
            if not new_links:
                continue

            rate_limited = False
            for link in new_links:
                guidance = extract_guidance(link['url'], client)
                if guidance == 'RATE_LIMITED':
                    logger.info("Rate limited on %s — skipping remaining concalls, will retry next run", symbol)
                    rate_limited = True
                    break
                if not guidance:
                    continue

                guidance = _normalize_concall(guidance)
                quarter = guidance['quarter'] or link.get('quarter', 'Unknown')
                if (symbol, quarter) in existing_quarters:
                    existing_urls.add(link['url'])
                    continue

                # Merge key_quote and analyst_concerns into existing columns
                highlights = guidance['highlights']
                if guidance.get('key_quote'):
                    highlights = [f"💬 {guidance['key_quote']}"] + highlights
                risks = guidance['risks']
                if guidance.get('analyst_concerns'):
                    risks = risks + [f"📊 {c}" for c in guidance['analyst_concerns']]

                row = {
                    'symbol': symbol,
                    'quarter': quarter,
                    'transcript_url': link['url'],
                    'company_summary': guidance.get('company_summary', ''),
                    'guidance': guidance['guidance'],
                    'actuals': guidance['actuals'],
                    'highlights': highlights,
                    'risks': risks,
                    'tone': guidance['tone'],
                    'tone_reasoning': guidance['tone_reasoning'],
                    'prev_guidance_met': guidance['prev_guidance_met'],
                    'key_quote': guidance.get('key_quote', ''),
                    'analyst_concerns': guidance.get('analyst_concerns', []),
                }
                # New fields — store in highlights/risks if DB columns don't exist yet
                try:
                    row['growth_drivers'] = guidance.get('growth_drivers', [])
                    row['market_position'] = guidance.get('market_position', {})
                    row['capex_cycle'] = guidance.get('capex_cycle', {})
                    sb.table('concall_guidance').upsert(row, on_conflict='symbol,quarter').execute()
                except Exception:
                    # Columns don't exist yet — store without new fields
                    del row['growth_drivers'], row['market_position'], row['capex_cycle']
                    sb.table('concall_guidance').upsert(row, on_conflict='symbol,quarter').execute()

                existing_quarters.add((symbol, quarter))
                existing_urls.add(link['url'])
                logger.info("  %s %s: %s", symbol, quarter, guidance['tone'])

                # Only notify once per symbol per run — the first processed link is the newest quarter.
                if symbol not in notified_symbols:
                    prev_q = None
                    prev_data = sb.table('concall_guidance').select('guidance').eq('symbol', symbol).neq('quarter', quarter).order('created_at', desc=True).limit(1).execute()
                    if prev_data.data:
                        prev_q = prev_data.data[0]
                    _notify_concall(symbol, quarter, guidance, prev_q)
                    notified_symbols.add(symbol)

                processed += 1
                rate_limit_hits = 0  # reset on success
                time.sleep(20)  # 20s between Gemini calls to avoid rate limits

            if rate_limited:
                rate_limit_hits += 1
                if rate_limit_hits >= 2:
                    logger.info("Stopping — hit rate limit %d times. %d concalls processed this run.", rate_limit_hits, processed)
                    break
                logger.info("Rate limited once on %s — cooling down 120s before continuing", symbol)
                time.sleep(120)
                continue

        except Exception:
            logger.exception("Failed: %s", symbol)

    logger.info("Done: %d new concalls processed", processed)


if __name__ == "__main__":
    main()
