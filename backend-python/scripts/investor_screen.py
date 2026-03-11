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
# Investment Checklist (forward-looking, concall-first):
# 1. Sunrise sector? → eliminate sunset
# 2. Gaining market share? → concall evidence of share gain
# 3. Future growth visibility? → concall guidance with specific numbers
# 4. Growth drivers clear? → capex, margin expansion, utilization, new products
# 5. Operating leverage? → OPM expanding + concall confirms margin trajectory
# 6. Forward PEG → PE / guided growth rate
# 7. Management credibility → beat prior guidance
#
# Past fundamentals are VALIDATION only, not primary signal.

SUNSET_SECTORS = {'Textiles', 'Sugar', 'Paper', 'Fertilizers', 'Mining & Minerals'}

def _parse_growth_from_guidance(guidance_list: list) -> Optional[float]:
    """Extract a numeric growth % from concall guidance entries."""
    import re
    for g in guidance_list:
        metric = (g.get('metric') or '').lower()
        target = g.get('target', '')
        if any(k in metric for k in ('revenue', 'sales', 'growth', 'topline', 'aum')):
            target_lower = str(target).lower()
            if 'double' in target_lower and 'digit' in target_lower:
                return 15.0
            if 'single' in target_lower and 'digit' in target_lower:
                return 7.0
            nums = re.findall(r'[\d.]+', str(target))
            if nums:
                vals = [float(n) for n in nums if float(n) < 200]
                if vals:
                    return sum(vals) / len(vals)
    return None

def score_stock(fund: Dict, profile: Dict, concall: Optional[Dict] = None) -> Dict:
    """Score a stock — concall-first, forward-looking."""
    score = 0
    max_score = 16
    reasons = []
    flags = []

    sg = fund.get('sales_growth_ttm')
    pg = fund.get('profit_growth_ttm')
    opm = fund.get('opm_latest')
    roe = fund.get('roe_3y')
    pe = fund.get('pe_ratio')
    sector = fund.get('sector')

    # ── 1. Sunrise sector ─────────────────────────────────────────────────
    if sector in SUNSET_SECTORS:
        return {'symbol': fund['symbol'], 'score': 0, 'max_score': max_score,
                'reasons': [], 'flags': ['⛔ Sunset sector'], 'sector': sector,
                'mcap': fund.get('market_cap'), 'pe': pe, 'peg': None,
                'sales_growth': sg, 'profit_growth': pg, 'roe': roe, 'opm': opm,
                'opm_expanding': None, 'tone': None, 'checklist': '⛔',
                'guided_growth': None, 'growth_drivers': [], 'gaining_share': None}

    guided_growth = None
    growth_drivers = []
    gaining_share = None

    if concall:
        # ── 2. Gaining market share (from concall) ────────────────────────
        mp = concall.get('market_position') or {}
        if mp.get('gaining_share') is True:
            score += 3
            evidence = mp.get('evidence', '')
            reasons.append(f"Gaining share: {evidence[:60]}" if evidence else "Gaining market share ✓")
            gaining_share = True
        elif mp.get('gaining_share') is False:
            flags.append("⚠ Losing market share")
            gaining_share = False

        # ── 3. Future growth visibility (from guidance) ───────────────────
        guidance = concall.get('guidance') or []
        guided_growth = _parse_growth_from_guidance(guidance)
        if guided_growth:
            if guided_growth >= 20:
                score += 3
                reasons.append(f"Guided growth {guided_growth:.0f}% — strong visibility")
            elif guided_growth >= 10:
                score += 2
                reasons.append(f"Guided growth {guided_growth:.0f}%")
            else:
                score += 1
                reasons.append(f"Guided growth {guided_growth:.0f}% — modest")

        # ── 4. Growth drivers — HOW will growth come? ─────────────────────
        drivers = concall.get('growth_drivers') or []
        growth_drivers = drivers
        high_impact = [d for d in drivers if d.get('impact') == 'high']
        if len(high_impact) >= 2:
            score += 3
            cats = [d.get('category', '?') for d in high_impact[:3]]
            reasons.append(f"Multiple growth drivers: {', '.join(cats)}")
        elif high_impact:
            score += 2
            reasons.append(f"Growth driver: {high_impact[0].get('driver', '')[:50]}")
        elif drivers:
            score += 1
            reasons.append(f"{len(drivers)} growth drivers identified")

        # Capex cycle — structural growth from investment
        capex = concall.get('capex_cycle') or {}
        if capex.get('new_capacity_online'):
            score += 1
            reasons.append(f"New capacity: {capex['new_capacity_online']}")
        if capex.get('utilization_current') and capex.get('utilization_target'):
            reasons.append(f"Utilization {capex['utilization_current']} → {capex['utilization_target']}")

        # ── 5. Operating leverage (concall + fundamentals) ────────────────
        margin_drivers = [d for d in drivers if d.get('category') in ('margin_expansion', 'operating_leverage', 'pricing_power')]
        if margin_drivers and fund.get('opm_expanding'):
            score += 2
            reasons.append(f"OPM expanding + mgmt confirms margin trajectory")
        elif fund.get('opm_expanding'):
            score += 1
            reasons.append(f"OPM expanding ({opm}%)")
        elif margin_drivers:
            score += 1
            reasons.append(f"Margin driver: {margin_drivers[0].get('driver', '')[:40]}")

        # ── 7. Management credibility ─────────────────────────────────────
        prev = concall.get('prev_guidance_met') or []
        beats = sum(1 for g in prev if g.get('verdict') == 'beat')
        misses = sum(1 for g in prev if g.get('verdict') == 'missed')
        if beats > misses:
            score += 1
            reasons.append(f"Beat {beats} prior guidance — credible mgmt")
        elif misses > beats:
            flags.append(f"⚠ Missed {misses} prior guidance")

        # Tone
        tone = concall.get('tone', '')
        if tone == 'confident':
            score += 1
            reasons.append("Mgmt tone: confident")
        elif tone == 'defensive':
            flags.append("⚠ Mgmt tone: defensive")

    # ── 6. Forward PEG (PE / guided growth) ───────────────────────────────
    peg = None
    fwd_growth = guided_growth or (pg if pg and pg > 0 else (sg if sg and sg > 0 else None))
    if pe and pe > 0 and fwd_growth and fwd_growth > 0:
        peg = round(pe / fwd_growth, 2)
        if peg <= 1.0:
            score += 2
            reasons.append(f"Fwd PEG {peg} ≤ 1 ✓")
        elif peg <= 2.0:
            score += 1
            reasons.append(f"Fwd PEG {peg}")
        elif peg > 3.0:
            flags.append(f"⚠ Fwd PEG {peg} — expensive")

    # ── Validation: past fundamentals confirm the story ───────────────────
    if sg and sg >= 20:
        reasons.append(f"Past SG {sg}% validates")
    if roe and roe >= 15:
        reasons.append(f"ROE {roe}%")

    # Verdict
    pct = score / max_score
    if pct >= 0.5:
        checklist = '✅ Deserves money'
    elif pct >= 0.3:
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
        'guided_growth': guided_growth,
        'growth_drivers': [d.get('category') for d in growth_drivers],
        'gaining_share': gaining_share,
    }


# ── 2b. Guidance trajectory — cross-quarter analysis ─────────────────────────

def analyze_guidance_trajectory(concall_history: List[Dict]) -> Dict:
    """Compare guidance across quarters to detect upgrades/downgrades/withdrawals.
    
    Returns: {trajectory: 'upgrading'|'stable'|'downgrading'|'withdrawn'|None,
              detail: str, score_adj: int}
    """
    if len(concall_history) < 2:
        return {'trajectory': None, 'detail': '', 'score_adj': 0}

    # Sort oldest → newest
    quarters = sorted(concall_history, key=lambda x: x.get('created_at', ''))

    # Extract guided growth from each quarter
    growth_by_q = []
    for q in quarters:
        g = _parse_growth_from_guidance(q.get('guidance') or [])
        growth_by_q.append({
            'quarter': q.get('quarter', '?'),
            'guided_growth': g,
            'has_guidance': bool(q.get('guidance')),
            'tone': q.get('tone', ''),
        })

    latest = growth_by_q[-1]
    prev = growth_by_q[-2]

    # Case 1: Had guidance before, now withdrawn (EPACK pattern)
    if prev['has_guidance'] and prev['guided_growth'] and not latest['guided_growth']:
        if latest['has_guidance']:
            # Has guidance but no growth number — vague
            return {
                'trajectory': 'withdrawn',
                'detail': f"Guided {prev['guided_growth']:.0f}% in {prev['quarter']}, no growth number in {latest['quarter']}",
                'score_adj': -2,
            }
        else:
            return {
                'trajectory': 'withdrawn',
                'detail': f"Guided {prev['guided_growth']:.0f}% in {prev['quarter']}, no guidance in {latest['quarter']}",
                'score_adj': -3,
            }

    # Case 2: Growth guidance downgraded (PNGJL pattern: 35% → 20%)
    if prev['guided_growth'] and latest['guided_growth']:
        delta = latest['guided_growth'] - prev['guided_growth']
        pct_change = delta / prev['guided_growth'] * 100

        if pct_change <= -25:
            return {
                'trajectory': 'downgrading',
                'detail': f"Guidance cut: {prev['guided_growth']:.0f}% → {latest['guided_growth']:.0f}% ({prev['quarter']} → {latest['quarter']})",
                'score_adj': -3,
            }
        elif pct_change <= -10:
            return {
                'trajectory': 'downgrading',
                'detail': f"Guidance lowered: {prev['guided_growth']:.0f}% → {latest['guided_growth']:.0f}%",
                'score_adj': -1,
            }
        elif pct_change >= 20:
            return {
                'trajectory': 'upgrading',
                'detail': f"Guidance raised: {prev['guided_growth']:.0f}% → {latest['guided_growth']:.0f}%",
                'score_adj': +2,
            }
        else:
            return {
                'trajectory': 'stable',
                'detail': f"Guidance steady: {prev['guided_growth']:.0f}% → {latest['guided_growth']:.0f}%",
                'score_adj': 0,
            }

    # Case 3: Tone deterioration
    tone_rank = {'confident': 3, 'neutral': 2, 'cautious': 1, 'defensive': 0}
    prev_tone = tone_rank.get(prev['tone'], 2)
    latest_tone = tone_rank.get(latest['tone'], 2)
    if latest_tone < prev_tone - 1:
        return {
            'trajectory': 'downgrading',
            'detail': f"Tone shift: {prev['tone']} → {latest['tone']}",
            'score_adj': -1,
        }

    return {'trajectory': None, 'detail': '', 'score_adj': 0}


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

    # Fetch all concalls — ALL quarters per symbol
    all_concalls_latest = {}
    all_concalls_history = {}
    r = sb.table('concall_guidance').select('*').order('created_at', desc=True).execute()
    for row in (r.data or []):
        sym = row['symbol']
        if sym not in all_concalls_latest:
            all_concalls_latest[sym] = row
        all_concalls_history.setdefault(sym, []).append(row)

    # Exclude portfolio stocks
    pf_set = set(profile['conviction_symbols'] + profile['hold_symbols'] + profile['exit_symbols'])

    results = []
    for fund in all_funds:
        sym = fund['symbol']
        if sym in pf_set:
            continue
        concall = all_concalls_latest.get(sym)
        scored = score_stock(fund, profile, concall)

        # Cross-quarter trajectory analysis
        history = all_concalls_history.get(sym, [])
        if len(history) >= 2:
            traj = analyze_guidance_trajectory(history)
            scored['score'] = max(0, scored['score'] + traj['score_adj'])
            scored['trajectory'] = traj['trajectory']
            if traj['detail']:
                if traj['score_adj'] > 0:
                    scored['reasons'].append(f"📈 {traj['detail']}")
                elif traj['score_adj'] < 0:
                    scored['flags'].append(f"📉 {traj['detail']}")
        else:
            scored['trajectory'] = None

        # Recalculate verdict after trajectory adjustment
        pct = scored['score'] / scored['max_score']
        if pct >= 0.5:
            scored['checklist'] = '✅ Deserves money'
        elif pct >= 0.3:
            scored['checklist'] = '🟡 Watchlist'
        else:
            scored['checklist'] = '❌ Pass'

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
        traj_str = f" | {c['trajectory']}" if c.get('trajectory') else ""
        logger.info("  %2d. %-15s %s  %d/%d | %s | SG=%s%% PG=%s%% OPM=%s%% PE=%s%s%s%s",
                     i, c['symbol'], c['checklist'], c['score'], c['max_score'],
                     c['sector'] or '?',
                     c['sales_growth'] or '?', c['profit_growth'] or '?',
                     c['opm'] or '?', c['pe'] or '?',
                     peg_str, tone_str, traj_str)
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
