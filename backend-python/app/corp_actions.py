"""Splits and bonus issues from NSE's daily report (the PR zip), by ex-date.

EOD2 adjusts prices from a list of corporate actions it refreshes about once a week, so one filed late is missed:
on 23 Dec 2026 BOSCHLTD had a 3:1 bonus and a 10-to-2 split (20 for 1) and EOD2 applied only the split. NSE's
report for the ex-date itself lists both.
"""
from __future__ import annotations

import io
import itertools
import logging
import math
import re
import urllib.request
import zipfile
from datetime import date
from functools import lru_cache
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)
URL = "https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR{d:%d%m%y}.zip"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
      "Referer": "https://www.nseindia.com/"}
SPLIT = re.compile(r"SPL\D*(\d+(?:\.\d+)?)\D+?(\d+(?:\.\d+)?)")
BONUS = re.compile(r"BONUS\D*(\d+)\s*:\s*(\d+)")
SERIES = {"EQ", "BE", "BZ"}


def factors_in(purpose: str) -> List[float]:
    """'FVSPLT FRM RS 10 TO RS 2' -> [5.0]; 'BONUS 3:1' -> [4.0]; a dividend -> []."""
    p, out = purpose.upper(), []
    m = SPLIT.search(p)
    if m and float(m.group(2)) > 0:
        out.append(float(m.group(1)) / float(m.group(2)))
    m = BONUS.search(p)
    if m and int(m.group(2)) > 0 and not re.search(r"DEB|PREF|NCRPS|DVR", p):
        out.append(1 + int(m.group(1)) / int(m.group(2)))
    return [f for f in out if f > 1]


def parse(text: str, day: date) -> Dict[str, List[float]]:
    """symbol -> the factors that took effect on `day`."""
    lines = text.splitlines()
    head = [h.strip().upper() for h in lines[0].split(",")]
    s, y, e, p = (head.index(k) for k in ("SERIES", "SYMBOL", "EX_DT", "PURPOSE"))
    seen, out = set(), {}
    for line in lines[1:]:
        c = [x.strip() for x in line.split(",")]
        if len(c) <= p or c[s] not in SERIES or c[e] != day.isoformat():
            continue
        for f in factors_in(",".join(c[p:])):
            if (c[y], f, c[p]) not in seen:          # the same action is listed once per series
                seen.add((c[y], f, c[p]))
                out.setdefault(c[y], []).append(f)
    return out


@lru_cache(maxsize=64)
def on_date(day: date) -> Optional[Dict[str, List[float]]]:
    """Splits and bonuses with this ex-date, or None if NSE's report can't be read."""
    try:
        with urllib.request.urlopen(urllib.request.Request(URL.format(d=day), headers=UA), timeout=30) as r:
            z = zipfile.ZipFile(io.BytesIO(r.read()))
        name = next(n for n in z.namelist() if n.lower().startswith("bc"))
        return parse(z.read(name).decode("latin-1"), day)
    except Exception as e:
        logger.warning("NSE corporate actions for %s not available: %s", day, e)
        return None


def missing_factor(jump: float, factors: List[float]) -> float:
    """How much of the day's actions the data still lacks: the combination (or none) closest to the opening jump."""
    combos = {1.0} | {math.prod(c) for n in range(1, len(factors) + 1) for c in itertools.combinations(factors, n)}
    return min(combos, key=lambda f: abs(math.log(jump / f)))
