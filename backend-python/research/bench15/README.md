# 15-year bench (2011 – 2026)

Tests the live F&O buy algorithm (`app/fno_setups.py`) and other strategies as
trades **and** as a portfolio: ₹10 lakh, N equal slots, 0.4% round-trip costs,
signals on a close, buys at the next open.

Data: Yahoo daily prices from 2010 for today's F&O list plus 71 stocks that
used to be in F&O (`former_fno_symbols.txt`). Demerger / unadjusted-bonus jumps
are split into separate segments (`BREAKS` in `core.py`). Known gaps: delisted
names (DHFL etc.) are missing; F&O membership is not point-in-time; no taxes.

```bash
cd backend-python
python research/bench15/fetch.py          # ~5 min, writes research/bench15/data/
python research/bench15/live_signals.py   # replay the live algorithm day by day
python research/bench15/run_trades.py     # every strategy x exit rule -> trades.pkl
python research/bench15/trade_stats.py    # per-trade table
python research/bench15/portfolio.py 10   # portfolio, 10 slots (pass 20 for 20)
python research/bench15/montecarlo.py     # luck band: random pick order, 16 runs
python research/bench15/combo.py          # live buys with 200 EMA / weekly RSI filters
python research/bench15/momentum_list.py  # top-60 momentum-list filter, refresh rates, plain top-30 holding
```

`momentum_list.py` applies the list itself, so for it run `live_signals.py --no-list` first.

`fetch.py` needs `yfinance`. Strategies and exit rules live in `core.py`
(`trader_signals`, `LIVE_EXITS`, `TRADER_EXITS`). The LIVE rows include the
200 EMA gate, since they call the live `build_long_candidates()`.

Results that shaped the live rules (Dec 2026, 10 slots, median of random orders):

| Strategy | CAGR | Worst fall |
|---|---|---|
| Live buys > 200 EMA, SL + 15% trail, monthly top-60 momentum list (live) | 27% | −33% |
| Weekly RSI > 70 in, < 65 out, monthly top-60 list (live) | 25% | −26% |
| Live buys as above, stop = 10-day low instead of the setup's stop (live since Dec 2026) | 30% | −33% |
| Plain top-30 momentum, equal weight, monthly rebalance | 35% | −33% |
| Plain top-30 momentum, half-yearly (like the Nifty200 Momentum 30 index) | 29% | −35% |
| Weekly RSI(14) > 70 in, < 65 out | 22% | −28% |
| Live buys > 200 EMA, SL + 15% trail | 23% | −30% |
| Live buys, SL + 15% trail | 19% | −30% |
| Live buys > 200 EMA, 4R target / 42 days (old exit) | 14% | −38% |
| Nifty 50, price only | 9.5% | −38% |

Top-60 list refreshed daily / weekly / 2-weekly / monthly: buys 23 / 24 / 26 / 27%,
weekly momentum 24 / 25 / 24 / 25%. **All of these run high.** Over 2023-26 the
same data put a Momentum 30 copy at 23% a year against 12% for the real ETF
(survivors only, equal weight, today's F&O list), so read the rows against
each other rather than as expected returns.
