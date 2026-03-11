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


# ── 2. Score all stocks against the investor checklist ────────────────────────
#
# Investment Checklist (from investor presentation):
# 1. Understand business model & industry → sunrise sector?
# 2. Gaining market share? (leaders or fast gainers)
# 3. High sales growth visibility for 2-3 years?
# 4. High pace of growth from structural CAPEX? (past investments producing growth)
# 5. Operating leverage? (OPM expanding, product mix, economies of scale)
# 6. Valuation vs Growth → PEG ratio
# Final: "This company deserves my money"

# Sunset sectors — structurally declining
SUNSET_SECTORS = {'Textiles', 'Sugar', 'Paper', 'Fertilizers', 'Mining & Minerals'}

def score_stock(fund: Dict, profile: Dict, concall: Optional[Dict] = None) -> Dict:
    """Score a stock against the investor's actual checklist."""
    score = 0
    max_score = 14
    reasons = []
    flags = []

    sg = fund.get('sales_growth_ttm')
    sg3 = fund.get('sales_growth_3y')
    pg = fund.get('profit_growth_ttm')
    pg3 = fund.get('profit_growth_3y')
    opm = fund.get('opm_latest')
    roe = fund.get('roe_3y')
    pe = fund.get('pe_ratio')
    sector = fund.get('sector')

    # ── 1. Sunrise sector (not sunset) ────────────────────────────────────
    if sector in SUNSET_SECTORS:
        flags.append(f"⛔ Sunset sector: {sector}")
        return {'symbol': fund['symbol'], 'score': 0, 'reasons': [], 'flags': flags,
                'sector': sector, 'mcap': fund.get('market_cap'), 'pe': pe,
                'sales_growth': sg, 'profit_growth': pg, 'roe': roe, 'opm': opm,
                'peg': None, 'tone': None, 'checklist': '⛔'}

    # ── 2. Gaining market share — sales growing faster than industry ──────
    # Proxy: high sales growth TTM + 3Y consistency
    if sg is not None and sg >= 20:
        score += 2
        reasons.append(f"Sales growth {sg}% — gaining share")
    elif sg is not None and sg >= 10:
        score += 1
        reasons.append(f"Sales growth {sg}%")

    if sg3 is not None and sg3 >= 15:
        score += 1
        reasons.append(f"3Y sales CAGR {sg3}% — consistent grower")

    # ── 3. High sales growth visibility (2-3 years) ──────────────────────
    # Proxy: both TTM and 3Y growth strong = runway likely continues
    if sg is not None and sg3 is not None and sg >= 15 and sg3 >= 15:
        score += 2
        reasons.append("Growth runway: TTM + 3Y both strong")
    # Concall guidance confirms visibility
    if concall and concall.get('guidance'):
        growth_guidance = [g for g in concall['guidance']
                          if any(k in g.get('metric', '').lower() for k in ('revenue', 'sales', 'growth'))]
        if growth_guidance:
            score += 1
            reasons.append(f"Mgmt guides: {growth_guidance[0].get('target', '?')}")

    # ── 4. Structural CAPEX producing growth ─────────────────────────────
    # Proxy: profit growth > sales growth = past CAPEX paying off
    if pg is not None and sg is not None and pg > sg and pg >= 20:
        score += 2
        reasons.append(f"Profit {pg}% > Sales {sg}% — CAPEX paying off")
    elif pg is not None and pg >= 20:
        score += 1
        reasons.append(f"Profit growth {pg}%")

    # ── 5. Operating leverage ────────────────────────────────────────────
    # OPM expanding = operating leverage kicking in
    if fund.get('opm_expanding'):
        score += 2
        reasons.append(f"OPM expanding ({opm}%) — operating leverage ✓")
    elif opm is not None and opm >= 15:
        score += 1
        reasons.append(f"OPM {opm}%")

    # ROE as quality check
    if roe is not None and roe >= 15:
        score += 1
        reasons.append(f"ROE {roe}%")

    # ── 6. Valuation vs Growth — PEG ratio ───────────────────────────────
    peg = None
    growth_rate = pg if pg and pg > 0 else (sg if sg and sg > 0 else None)
    if pe is not None and pe > 0 and growth_rate and growth_rate > 0:
        peg = round(pe / growth_rate, 2)
        if peg <= 1.0:
            score += 2
            reasons.append(f"PEG {peg} ≤ 1 — growth at reasonable price ✓")
        elif peg <= 2.0:
            score += 1
            reasons.append(f"PEG {peg}")
        elif peg > 3.0:
            flags.append(f"⚠ PEG {peg} — expensive vs growth")

    # ── Bonus: Concall signals ───────────────────────────────────────────
    if concall:
        tone = concall.get('tone', '')
        if tone in ('confident', 'optimistic', 'bullish'):
            score += 1
            reasons.append(f"Mgmt tone: {tone}")
        # Guidance met = management credibility
        if concall.get('prev_guidance_met'):
            beats = sum(1 for g in concall['prev_guidance_met'] if g.get('verdict') == 'beat')
            if beats > 0:
                score += 1
                reasons.append(f"Beat {beats} prior guidance")

    # Checklist verdict
    pct = score / max_score
    if pct >= 0.6:
        checklist = '✅ Deserves money'
    elif pct >= 0.4:
        checklist = '🟡 Watchlist'
    else:
        checklist = '❌ Pass'

    return {
        'symbol': fund['symbol'],
        'score': score,
        'max_score': max_score,
        'reasons': reasons,
        'flags': flags,
        'sector': sector,
        'mcap': fund.get('market_cap'),
        'pe': pe,
        'peg': peg,
        'sales_growth': sg,
        'profit_growth': pg,
        'roe': roe,
        'opm': opm,
        'opm_expanding': fund.get('opm_expanding'),
        'tone': concall.get('tone') if concall else None,
        'checklist': checklist,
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
        if scored['score'] >= 3 or scored.get('checklist', '').startswith('✅'):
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

    logger.info("\n🎯 TOP CANDIDATES:")
    for i, c in enumerate(candidates[:25], 1):
        peg_str = f" PEG={c['peg']}" if c.get('peg') else ""
        tone_str = f" | {c['tone']}" if c['tone'] else ""
        logger.info("  %2d. %-15s %s  %d/%d | %s | SG=%s%% PG=%s%% OPM=%s%% ROE=%s%% PE=%s%s%s",
                     i, c['symbol'], c['checklist'], c['score'], c['max_score'],
                     c['sector'] or '?',
                     c['sales_growth'] or '?', c['profit_growth'] or '?',
                     c['opm'] or '?', c['roe'] or '?', c['pe'] or '?',
                     peg_str, tone_str)
        if c['reasons']:
            logger.info("      → %s", ' · '.join(c['reasons'][:5]))
        if c.get('flags'):
            logger.info("      ⚠ %s", ' · '.join(c['flags']))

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
