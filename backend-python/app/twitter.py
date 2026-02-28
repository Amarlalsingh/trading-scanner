"""Twitter/X posting for daily signal alerts and market summaries.

Setup:
1. Apply for Twitter Developer account at developer.twitter.com
2. Create a project + app (Free tier is enough — 1500 tweets/month)
3. Generate API keys under your app → Keys and Tokens
4. Add to GitHub Actions secrets (or .env for local testing):
   TWITTER_API_KEY
   TWITTER_API_SECRET
   TWITTER_ACCESS_TOKEN
   TWITTER_ACCESS_SECRET

Install: pip install tweepy
"""
import logging
import os
from datetime import date

logger = logging.getLogger(__name__)

TWITTER_API_KEY = os.environ.get('TWITTER_API_KEY')
TWITTER_API_SECRET = os.environ.get('TWITTER_API_SECRET')
TWITTER_ACCESS_TOKEN = os.environ.get('TWITTER_ACCESS_TOKEN')
TWITTER_ACCESS_SECRET = os.environ.get('TWITTER_ACCESS_SECRET')


def _get_client():
    """Return tweepy Client or None if not configured."""
    if not all([TWITTER_API_KEY, TWITTER_API_SECRET, TWITTER_ACCESS_TOKEN, TWITTER_ACCESS_SECRET]):
        logger.debug("Twitter not configured — skipping")
        return None
    try:
        import tweepy
        return tweepy.Client(
            consumer_key=TWITTER_API_KEY,
            consumer_secret=TWITTER_API_SECRET,
            access_token=TWITTER_ACCESS_TOKEN,
            access_token_secret=TWITTER_ACCESS_SECRET,
        )
    except ImportError:
        logger.warning("tweepy not installed — run: pip install tweepy")
        return None


def post_daily_signals(signals: list):
    """Post today's top breakout signals to Twitter.

    Format:
        🔍 Today's Breakouts — Feb 28

        📈 POLYCAB — 52W Breakout
        📈 DIXON — Trendline Break
        📉 BANKBARODA — EMA Surfer

        Full list → scanbreakout.com/scan
        #NSE #SwingTrading #Nifty500
    """
    client = _get_client()
    if not client:
        return

    # Only breakout signals, sorted by confidence
    breakouts = [
        s for s in signals
        if s.get('drawing', {}).get('status') in ('BREAKOUT', '52W_BREAKOUT', 'BREAKOUT_WEAK')
    ]
    breakouts.sort(key=lambda s: s.get('confidence', 0), reverse=True)

    if not breakouts:
        logger.info("Twitter: no breakout signals today, skipping")
        return

    today_str = date.today().strftime('%b %d')
    lines = [f"🔍 Today's Breakouts — {today_str}\n"]

    for s in breakouts[:5]:  # max 5 to keep tweet short
        icon = '📈' if s.get('signal_type') == 'BUY' else '📉'
        pattern = s.get('pattern', '').replace(' (W)', ' Weekly')
        lines.append(f"{icon} #{s['symbol']} — {pattern}")

    remaining = len(breakouts) - 5
    if remaining > 0:
        lines.append(f"\n+{remaining} more on scanbreakout.com/scan")
    else:
        lines.append(f"\nscanbreakout.com/scan")

    lines.append("#NSE #SwingTrading #Nifty500 #StockMarket")

    tweet = '\n'.join(lines)
    try:
        client.create_tweet(text=tweet)
        logger.info("Twitter: daily signals posted (%d breakouts)", len(breakouts))
    except Exception:
        logger.exception("Twitter: failed to post daily signals")


def post_market_summary(breadth: dict, nifty_change: float):
    """Post daily market summary to Twitter.

    Format:
        📊 Market Pulse — Feb 28

        Nifty 50: +0.8%
        Stocks above 200 SMA: 58%
        New 52W Highs: 42 | Lows: 11
        Regime: HEALTHY ✅

        scanbreakout.com/market
        #Nifty #NSE #MarketPulse
    """
    client = _get_client()
    if not client:
        return

    today_str = date.today().strftime('%b %d')
    above_200 = breadth.get('above_200_pct', 0)
    highs = breadth.get('new_52w_highs', 0)
    lows = breadth.get('new_52w_lows', 0)
    hl = breadth.get('hl_ratio', 0)
    p50 = breadth.get('above_50_pct', 0)

    if hl >= 2 and p50 >= 55:
        regime, emoji = 'STRONG', '🚀'
    elif hl >= 1 and p50 >= 45:
        regime, emoji = 'HEALTHY', '✅'
    elif p50 >= 35:
        regime, emoji = 'MIXED', '⚠️'
    else:
        regime, emoji = 'WEAK', '🔴'

    nifty_str = f"+{nifty_change:.1f}%" if nifty_change >= 0 else f"{nifty_change:.1f}%"

    tweet = (
        f"📊 Market Pulse — {today_str}\n\n"
        f"Nifty 50: {nifty_str}\n"
        f"Stocks above 200 SMA: {above_200}%\n"
        f"52W Highs: {highs} | Lows: {lows}\n"
        f"Regime: {regime} {emoji}\n\n"
        f"scanbreakout.com/market\n"
        f"#Nifty #NSE #MarketPulse #IndianStockMarket"
    )

    try:
        client.create_tweet(text=tweet)
        logger.info("Twitter: market summary posted")
    except Exception:
        logger.exception("Twitter: failed to post market summary")
