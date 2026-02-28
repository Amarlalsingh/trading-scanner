"""Shared market utility functions used across telegram, twitter, and daily_run."""


def get_regime(breadth: dict) -> tuple[str, str]:
    """Compute market regime label and emoji from breadth data.

    Returns:
        (regime, emoji) — e.g. ('HEALTHY', '✅')
    """
    hl = breadth.get('hl_ratio', 0)
    p50 = breadth.get('above_50_pct', 0)

    if hl >= 2 and p50 >= 55:
        return 'STRONG', '🚀'
    if hl >= 1 and p50 >= 45:
        return 'HEALTHY', '✅'
    if p50 >= 35:
        return 'MIXED', '⚠️'
    return 'WEAK', '🔴'


def fetch_nifty_change(sb) -> tuple[float, float]:
    """Fetch latest Nifty 50 close and day-over-day change %.

    Args:
        sb: Supabase client

    Returns:
        (close, change_pct)
    """
    row = sb.table('indices').select('close').eq('name', 'Nifty 50').order('date', desc=True).limit(2).execute()
    if not row.data:
        return 0.0, 0.0
    close = float(row.data[0]['close'])
    prev = float(row.data[1]['close']) if len(row.data) > 1 else close
    change = (close - prev) / prev * 100 if prev else 0.0
    return close, change


def fetch_breadth(sb) -> dict:
    """Fetch current market breadth snapshot from market_cache."""
    row = sb.table('market_cache').select('data').eq('sector', '_breadth').limit(1).execute()
    return row.data[0]['data'] if row.data else {}
