"""Investor Stock-Picking Analyzer

Reverse-engineers an investor's stock-picking logic by:
1. Profiling portfolio stocks (fundamentals + concall + technicals)
2. Extracting common patterns across 'increase' and 'new' picks
3. Screening all stocks against the derived profile
4. Outputting ranked candidates that match the investor's style

Usage:
    python scripts/investor_screen.py
"""
import os
import sys
import json
import logging
from statistics import median
from typing import Dict, List, Optional

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

from supabase import create_client

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("investor_screen")

sb = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))


# ── 1. Profile the investor's picks ──────────────────────────────────────────

def build_investor_profile() -> Dict:
    """Analyze portfolio stocks to extract the investor's preferences."""
    # Get portfolio
    r = sb.table('market_cache').select('data').eq('sector', '_portfolio').limit(1).execute()
    if not r.data:
        logger.error("No portfolio data found")
        return {}
    pf = r.data[0]['data']

    # Conviction picks = 'increase' + 'new' (what the investor is actively buying)
    conviction = [s['symbol'] for s in pf.get('increase', []) + pf.get('new', [])]
    holds = [s['symbol'] for s in pf.get('hold', [])]
    exits = [s['symbol'] for s in pf.get('trim', []) + pf.get('eliminate', [])]
    all_pf = conviction + holds + exits

    logger.info("Portfolio: %d conviction, %d hold, %d exit", len(conviction), len(holds), len(exits))

    # Get fundamentals for all portfolio stocks
    funds = {}
    r = sb.table('fundamentals').select('*').in_('symbol', all_pf).execute()
    for row in (r.data or []):
        funds[row['symbol']] = row

    # Get concall data
    concalls = {}
    r = sb.table('concall_guidance').select('*').in_('symbol', all_pf).execute()
    for row in (r.data or []):
        concalls.setdefault(row['symbol'], []).append(row)

    # Extract patterns from conviction picks
    conv_funds = [funds[s] for s in conviction if s in funds]

    def safe_vals(key):
        return [f[key] for f in conv_funds if f.get(key) is not None]

    profile = {
        'conviction_symbols': conviction,
        'hold_symbols': holds,
        'exit_symbols': exits,
        # Fundamental ranges (from conviction picks)
        'sales_growth_ttm': {'median': median(safe_vals('sales_growth_ttm')) if safe_vals('sales_growth_ttm') else None,
                             'min': min(safe_vals('sales_growth_ttm')) if safe_vals('sales_growth_ttm') else None},
        'profit_growth_ttm': {'median': median(safe_vals('profit_growth_ttm')) if safe_vals('profit_growth_ttm') else None,
                              'min': min(safe_vals('profit_growth_ttm')) if safe_vals('profit_growth_ttm') else None},
        'sales_growth_3y': {'median': median(safe_vals('sales_growth_3y')) if safe_vals('sales_growth_3y') else None,
                            'min': min(safe_vals('sales_growth_3y')) if safe_vals('sales_growth_3y') else None},
        'roe_3y': {'median': median(safe_vals('roe_3y')) if safe_vals('roe_3y') else None,
                   'min': min(safe_vals('roe_3y')) if safe_vals('roe_3y') else None},
        'opm_latest': {'median': median(safe_vals('opm_latest')) if safe_vals('opm_latest') else None,
                       'min': min(safe_vals('opm_latest')) if safe_vals('opm_latest') else None},
        'pe_ratio': {'median': median(safe_vals('pe_ratio')) if safe_vals('pe_ratio') else None,
                     'max': max(safe_vals('pe_ratio')) if safe_vals('pe_ratio') else None},
        # Sectors the investor likes
        'preferred_sectors': list(set(f.get('sector') for f in conv_funds if f.get('sector'))),
        # Concall tone preference
        'preferred_tones': [],
        # Market cap range
        'mcap_range': {'min': min(safe_vals('market_cap')) if safe_vals('market_cap') else None,
                       'max': max(safe_vals('market_cap')) if safe_vals('market_cap') else None},
    }

    # Analyze concall tones for conviction picks
    tones = []
    for sym in conviction:
        for cc in concalls.get(sym, []):
            if cc.get('tone'):
                tones.append(cc['tone'])
    if tones:
        profile['preferred_tones'] = list(set(tones))

    return profile


# ── 2. Score all stocks against the profile ───────────────────────────────────

def score_stock(fund: Dict, profile: Dict, concall: Optional[Dict] = None) -> Dict:
    """Score a stock against the investor profile. Returns score breakdown."""
    score = 0
    reasons = []

    # Sales growth TTM
    sg = fund.get('sales_growth_ttm')
    p = profile['sales_growth_ttm']
    if sg is not None and p['min'] is not None:
        if sg >= p['median']:
            score += 2
            reasons.append(f"Sales growth {sg}% ≥ median {p['median']}%")
        elif sg >= p['min']:
            score += 1
            reasons.append(f"Sales growth {sg}% ≥ min {p['min']}%")

    # Profit growth TTM
    pg = fund.get('profit_growth_ttm')
    p = profile['profit_growth_ttm']
    if pg is not None and p['min'] is not None:
        if pg >= p['median']:
            score += 2
            reasons.append(f"Profit growth {pg}% ≥ median {p['median']}%")
        elif pg >= p['min']:
            score += 1

    # 3Y sales growth
    sg3 = fund.get('sales_growth_3y')
    p = profile['sales_growth_3y']
    if sg3 is not None and p['min'] is not None:
        if sg3 >= p['median']:
            score += 1
            reasons.append(f"3Y sales growth {sg3}%")

    # ROE
    roe = fund.get('roe_3y')
    p = profile['roe_3y']
    if roe is not None and p['min'] is not None:
        if roe >= p['median']:
            score += 2
            reasons.append(f"ROE {roe}% ≥ median {p['median']}%")
        elif roe >= p['min']:
            score += 1

    # OPM
    opm = fund.get('opm_latest')
    p = profile['opm_latest']
    if opm is not None and p['min'] is not None:
        if opm >= p['median']:
            score += 1
        if fund.get('opm_expanding'):
            score += 1
            reasons.append("OPM expanding")

    # PE — investor tolerates high PE for growth
    pe = fund.get('pe_ratio')
    p = profile['pe_ratio']
    if pe is not None and p['max'] is not None:
        if pe <= p['median']:
            score += 1
            reasons.append(f"PE {pe} ≤ median {p['median']}")

    # Sector match
    if fund.get('sector') in profile['preferred_sectors']:
        score += 1
        reasons.append(f"Sector: {fund['sector']}")

    # Concall tone
    if concall and concall.get('tone') in ('confident', 'optimistic', 'bullish'):
        score += 2
        reasons.append(f"Concall tone: {concall['tone']}")

    # Guidance met (management credibility)
    if concall and concall.get('prev_guidance_met'):
        beats = sum(1 for g in concall['prev_guidance_met'] if g.get('verdict') == 'beat')
        if beats > 0:
            score += 1
            reasons.append(f"Beat {beats} guidance targets")

    return {
        'symbol': fund['symbol'],
        'score': score,
        'reasons': reasons,
        'sector': fund.get('sector'),
        'mcap': fund.get('market_cap'),
        'pe': pe,
        'sales_growth': sg,
        'profit_growth': pg,
        'roe': roe,
        'opm': opm,
        'tone': concall.get('tone') if concall else None,
    }


# ── 3. Screen and rank ───────────────────────────────────────────────────────

def screen_stocks(profile: Dict) -> List[Dict]:
    """Screen all stocks and rank by similarity to investor profile."""
    # Fetch all fundamentals
    all_funds = []
    offset = 0
    while True:
        batch = sb.table('fundamentals').select('*').range(offset, offset + 1000).execute().data or []
        all_funds.extend(batch)
        if len(batch) < 1000:
            break
        offset += 1000

    logger.info("Screening %d stocks against investor profile", len(all_funds))

    # Fetch all concalls (latest quarter per symbol)
    all_concalls = {}
    r = sb.table('concall_guidance').select('*').order('created_at', desc=True).execute()
    for row in (r.data or []):
        if row['symbol'] not in all_concalls:
            all_concalls[row['symbol']] = row

    # Exclude portfolio stocks
    pf_set = set(profile['conviction_symbols'] + profile['hold_symbols'] + profile['exit_symbols'])

    results = []
    for fund in all_funds:
        sym = fund['symbol']
        if sym in pf_set:
            continue
        concall = all_concalls.get(sym)
        scored = score_stock(fund, profile, concall)
        if scored['score'] >= 3:  # minimum threshold
            results.append(scored)

    results.sort(key=lambda x: x['score'], reverse=True)
    return results


def main():
    logger.info("Building investor profile from portfolio...")
    profile = build_investor_profile()
    if not profile:
        return

    logger.info("Investor Profile:")
    logger.info("  Conviction picks: %s", profile['conviction_symbols'])
    logger.info("  Sales growth TTM: median=%s, min=%s", profile['sales_growth_ttm']['median'], profile['sales_growth_ttm']['min'])
    logger.info("  Profit growth TTM: median=%s, min=%s", profile['profit_growth_ttm']['median'], profile['profit_growth_ttm']['min'])
    logger.info("  ROE 3Y: median=%s, min=%s", profile['roe_3y']['median'], profile['roe_3y']['min'])
    logger.info("  OPM: median=%s, min=%s", profile['opm_latest']['median'], profile['opm_latest']['min'])
    logger.info("  PE: median=%s, max=%s", profile['pe_ratio']['median'], profile['pe_ratio']['max'])
    logger.info("  Preferred sectors: %s", profile['preferred_sectors'])
    logger.info("  Preferred tones: %s", profile['preferred_tones'])

    logger.info("\nScreening all stocks...")
    candidates = screen_stocks(profile)

    logger.info("\n🎯 TOP CANDIDATES (score ≥ 5):")
    for i, c in enumerate(candidates[:20], 1):
        tone_str = f" | tone={c['tone']}" if c['tone'] else ""
        logger.info("  %2d. %-15s score=%d | %s | PE=%s SG=%s%% PG=%s%% ROE=%s%% OPM=%s%%%s",
                     i, c['symbol'], c['score'], c['sector'] or '?',
                     c['pe'] or '?', c['sales_growth'] or '?', c['profit_growth'] or '?',
                     c['roe'] or '?', c['opm'] or '?', tone_str)
        if c['reasons']:
            logger.info("      → %s", ' · '.join(c['reasons'][:4]))

    # Store results in market_cache for frontend display
    top_30 = candidates[:30]
    sb.table('market_cache').upsert({
        'sector': '_investor_screen',
        'data': {
            'profile': {k: v for k, v in profile.items() if k not in ('conviction_symbols', 'hold_symbols', 'exit_symbols')},
            'candidates': top_30,
            'updated': str(pd.Timestamp.now().date()) if 'pd' in dir() else None,
        }
    }, on_conflict='sector').execute()
    logger.info("\nStored top %d candidates in market_cache", len(top_30))


if __name__ == "__main__":
    main()
