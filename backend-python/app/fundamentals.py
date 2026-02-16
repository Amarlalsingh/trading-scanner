"""Fetch fundamental data (market cap, P/E, EPS) from MoneyControl."""
import logging
import json
import httpx
from typing import Dict, Optional, List

logger = logging.getLogger("fundamentals")

BASE_URL = "https://www.moneycontrol.com"
HEADERS = {
    'Accept': 'application/json, text/plain, */*',
    'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0',
    'accept-version': '7.9.0',
}


def _get_mc_ticker(symbol: str, client: httpx.Client) -> Optional[str]:
    """Get MoneyControl ticker ID for an NSE symbol."""
    try:
        r = client.get(f"{BASE_URL}/mccode/common/autosuggestion_solr.php/",
                       params={'classic': 'true', 'query': symbol, 'type': '1', 'format': 'json', 'callback': 'suggest1'})
        data = json.loads(r.text[9:-1])
        if data:
            # Try exact match first
            for item in data:
                if item.get('nse_scrip_code', '').upper() == symbol.upper():
                    return item['sc_id']
            return data[0]['sc_id']
    except Exception:
        pass
    return None


def _get_overview(ticker: str, client: httpx.Client) -> Dict:
    """Get overview mini statement from MoneyControl."""
    try:
        r = client.get(f"{BASE_URL}/mc/widget/mcfinancials/getFinancialData",
                       params={'classic': 'true', 'referenceId': 'overview', 'requestType': 'C',
                               'scId': ticker, 'frequency': '12'})
        # Parse the HTML response for key metrics
        import re
        text = r.text

        # Extract market cap from the page
        metrics = {}

        # Try parsing as JSON data blocks
        try:
            import io
            import pandas as pd
            dfs = pd.read_html(io.StringIO(text))
            if dfs:
                df = dfs[0]
                df.columns = [str(c).strip() for c in df.columns]
                for _, row in df.iterrows():
                    key = str(row.iloc[0]).strip().lower()
                    val = str(row.iloc[1]).strip()
                    if 'market cap' in key:
                        metrics['market_cap'] = _parse_number(val)
                    elif 'p/e' in key or 'pe ratio' in key:
                        metrics['pe_ratio'] = _parse_float(val)
                    elif 'p/b' in key or 'pb ratio' in key:
                        metrics['pb_ratio'] = _parse_float(val)
                    elif 'eps' in key and 'basic' in key:
                        metrics['eps'] = _parse_float(val)
                    elif 'face value' in key:
                        metrics['face_value'] = _parse_float(val)
                    elif 'sector' in key:
                        metrics['sector'] = val
                    elif 'industry' in key:
                        metrics['industry'] = val
        except Exception:
            pass

        return metrics
    except Exception as e:
        logger.debug(f"Overview fetch failed: {e}")
        return {}


def _parse_number(val: str) -> Optional[int]:
    """Parse market cap like '1,23,456' or '1.2 Cr' to integer."""
    try:
        val = val.replace(',', '').replace(' ', '').strip()
        if 'Cr' in val:
            return int(float(val.replace('Cr', '')) * 10000000)
        return int(float(val))
    except Exception:
        return None


def _parse_float(val: str) -> Optional[float]:
    try:
        return float(val.replace(',', '').strip())
    except Exception:
        return None


def fetch_fundamentals(symbols: List[str]) -> List[Dict]:
    """Fetch fundamentals for a list of symbols from MoneyControl."""
    results = []
    with httpx.Client(headers=HEADERS, timeout=10, follow_redirects=True) as client:
        # Hit homepage first for cookies
        try:
            client.get(BASE_URL)
        except Exception:
            pass

        for sym in symbols:
            try:
                ticker = _get_mc_ticker(sym, client)
                if not ticker:
                    continue

                overview = _get_overview(ticker, client)
                if overview:
                    overview['symbol'] = sym
                    results.append(overview)
                    logger.info(f"{sym}: mcap={overview.get('market_cap')} pe={overview.get('pe_ratio')}")
            except Exception as e:
                logger.debug(f"{sym}: failed - {e}")
                continue

    return results
