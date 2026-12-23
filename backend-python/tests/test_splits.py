"""Split and bonus adjustment. No network: NSE's list is passed in."""
import os
import sys
import types
import unittest
from datetime import date, timedelta
from unittest import mock

import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
sys.modules.setdefault("supabase", types.SimpleNamespace(create_client=None, Client=object))
from app import corp_actions, ingest  # noqa: E402

D = date(2026, 12, 23)
BC = """SERIES,SYMBOL,SECURITY,RECORD_DT,BC_STRT_DT,BC_END_DT,EX_DT,ND_STRT_DT,ND_END_DT,PURPOSE
BE,BOSCHLTD,Bosch Limited,2026-12-23,,,2026-12-23,,,BONUS 3:1
EQ,BOSCHLTD,Bosch Limited,2026-12-23,,,2026-12-23,,,BONUS 3:1
EQ,BOSCHLTD,Bosch Limited,2026-12-23,,,2026-12-23,,,FVSPLT FRM RS 10 TO RS 2
EQ,SBCL,Shivalik Bimetal Con. Ltd,2026-12-24,,,2026-12-24,,,BONUS 2:1
EQ,XYZ,Xyz Ltd,2026-12-23,,,2026-12-23,,,INTDIV - RS 5 PER SHARE"""


def bosch(applied: float) -> pd.DataFrame:
    """22-23 Dec 2026 as EOD2 would hold it after applying `applied` of the 20x."""
    p = pd.DataFrame({"open": [59300.0, 56600.0], "high": [59350.0, 57540.0], "low": [56165.0, 54735.0], "close": [56600.0, 54735.0]}) / applied
    p.loc[2] = [2815.0, 3275.0, 2765.0, 3270.0]
    return p.assign(date=[D - timedelta(days=2), D - timedelta(days=1), D], volume=[89092.0, 101565.0, 6315862.0])


class Splits(unittest.TestCase):
    def adjusted(self, applied, official):
        with mock.patch.object(corp_actions, "on_date", return_value=official):
            return ingest._adjust_splits(bosch(applied), "BOSCHLTD")

    def test_reads_nse_list(self):
        self.assertEqual({k: sorted(v) for k, v in corp_actions.parse(BC, D).items()}, {"BOSCHLTD": [4.0, 5.0]})
        self.assertEqual(corp_actions.factors_in("FV SPLIT RS.10/- TO RE.1/-"), [10.0])
        self.assertEqual(corp_actions.factors_in("BONUS 1:2"), [1.5])
        self.assertEqual(corp_actions.factors_in("BONUS DEB 1:1"), [])

    def test_bosch_whatever_the_source_already_applied(self):
        for applied in (1, 4, 5, 20):
            df = self.adjusted(applied, {"BOSCHLTD": [5.0, 4.0]})
            self.assertAlmostEqual(df.close.iloc[1], 2736.75, delta=0.05)

    def test_bosch_without_the_list_still_lands_on_4(self):
        self.assertAlmostEqual(self.adjusted(5, None).close.iloc[1], 2736.75, delta=0.05)
        self.assertAlmostEqual(self.adjusted(1, None).close.iloc[1], 2736.75, delta=0.05)

    def test_a_crash_is_not_a_split(self):
        df = bosch(20)
        df.loc[2, ["open", "high", "low", "close"]] = [2700.0, 2710.0, 1500.0, 1600.0]     # opened flat, then fell 41%
        with mock.patch.object(corp_actions, "on_date", return_value={}):
            self.assertAlmostEqual(ingest._adjust_splits(df, "BOSCHLTD").close.iloc[1], 2736.75)


if __name__ == "__main__":
    unittest.main()
