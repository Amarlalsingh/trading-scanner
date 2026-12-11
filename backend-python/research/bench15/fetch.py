"""Download 2010+ daily prices from Yahoo for the bench (current + former F&O names) and the Nifty.

  python research/bench15/fetch.py            # writes research/bench15/data (or $BENCH15_DATA)
"""
import os, sys
import pandas as pd
import yfinance as yf

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("BENCH15_DATA", os.path.join(HERE, "data"))


def fetch(listfile, outdir):
    os.makedirs(outdir, exist_ok=True)
    syms = [s.strip() for s in open(listfile) if s.strip()]
    df = yf.download([s + ".NS" for s in syms], start="2010-01-01", interval="1d", group_by="ticker",
                     auto_adjust=True, threads=True, progress=False)
    got = 0
    for s in syms:
        try:
            d = df[s + ".NS"].dropna(subset=["Close"]).reset_index()
        except KeyError:
            continue
        d = d[d.Volume > 0]
        if len(d) < 300:
            continue
        d.columns = [c.lower() for c in d.columns]
        d[["date", "open", "high", "low", "close", "volume"]].to_csv(f"{outdir}/{s}.csv", index=False)
        got += 1
    print(f"{listfile}: {got}/{len(syms)}")


if __name__ == "__main__":
    fetch(os.path.join(HERE, "fno_symbols.txt"), os.path.join(DATA, "data15"))
    fetch(os.path.join(HERE, "former_fno_symbols.txt"), os.path.join(DATA, "data15_ex"))
    ix = yf.download(["^NSEI"], start="2010-01-01", auto_adjust=True, progress=False)["Close"]
    ix.to_csv(os.path.join(DATA, "index15.csv"))
