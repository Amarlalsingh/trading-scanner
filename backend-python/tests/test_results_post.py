"""Checks for the upcoming-results list: reading and merging the NSE and BSE calendars, the post's text, and when it is
sent. Nothing here talks to NSE, BSE, Telegram, R2 or Supabase.

    cd backend-python && python -m unittest tests.test_results_post -v
"""
from __future__ import annotations

import os
import sys
import unittest
from datetime import date, datetime
from unittest import mock

import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHANNEL_ID", "R2_ACCESS_KEY_ID", "RESULTS_TELEGRAM"):
    os.environ.pop(k, None)

from app import result_calendar as rc  # noqa: E402
import fno_gate  # noqa: E402
import results_post as rp  # noqa: E402

D = date.fromisoformat
T = D("2027-01-11")


def nse(sym, day, purpose="Financial Results", desc="To consider and approve the financial results"):
    return {"symbol": sym, "company": sym + " Limited", "purpose": purpose, "bm_desc": desc, "date": day}


def bse(sym, day):
    return {"scrip_Code": "1", "short_name": sym, "Long_Name": sym + " LTD", "meeting_date": day}


def row(sym, iso):
    return {"symbol": sym, "company": sym, "meeting_date": iso}


class Calendar(unittest.TestCase):
    def fetch(self, n, b, syms=("TCS", "MCX", "INFY")):
        def src(v):
            def f():
                if isinstance(v, Exception):
                    raise v
                return v
            return f
        return rc.fetch(syms, T, {"NSE": src(n), "BSE": src(b)})[0]

    def test_only_result_meetings(self):
        rows = rc.parse_nse([nse("TCS", "12-Jan-2027"), nse("PATANJALI", "14-Jan-2027", "Buyback", "To consider buyback"),
                             nse("M&M", "02-Feb-2027", "Other business matters", "To approve the Unaudited Financial Results"),
                             {"symbol": "X", "date": None, "purpose": None, "bm_desc": None}])
        self.assertEqual([r["symbol"] for r in rows], ["TCS", "M&M"])

    def test_company_only_on_bse_is_kept(self):
        rows = self.fetch(rc.parse_nse([nse("TCS", "12-Jan-2027")]), rc.parse_bse([bse("MCX", "20 Jan 2027"), bse("TCS", "12 Jan 2027")]))
        self.assertEqual([(r["symbol"], r["meeting_date"]) for r in rows], [("TCS", "2027-01-12"), ("MCX", "2027-01-20")])

    def test_different_dates_keep_the_earlier_and_past_dates_go(self):
        rows = self.fetch(rc.parse_nse([nse("TCS", "13-Jan-2027"), nse("INFY", "08-Jan-2027")]), rc.parse_bse([bse("TCS", "12 Jan 2027")]))
        self.assertEqual([(r["symbol"], r["meeting_date"]) for r in rows], [("TCS", "2027-01-12")])

    def test_one_source_down_is_fine_both_down_is_not(self):
        ok = rc.parse_nse([nse("TCS", "12-Jan-2027")])
        self.assertEqual(len(self.fetch(ok, RuntimeError("403"))), 1)
        with self.assertRaises(RuntimeError):
            self.fetch(RuntimeError("403"), [])

    def test_stocks_outside_our_lists_are_left_out(self):
        self.assertEqual(self.fetch(rc.parse_nse([nse("SOMESMALLCAP", "12-Jan-2027")]), []), [])

    def test_a_moved_date_replaces_the_old_one(self):
        sb = mock.MagicMock()
        q = sb.table.return_value
        q.select.return_value.gte.return_value.execute.return_value.data = [row("TCS", "2027-01-12"), row("INFY", "2027-01-13")]
        rc.save(sb, [row("TCS", "2027-01-14")], T)
        q.upsert.assert_called_once()
        self.assertEqual(q.delete.return_value.eq.call_args_list, [mock.call("symbol", "TCS")])   # INFY is untouched
        q.delete.return_value.eq.return_value.eq.assert_called_once_with("meeting_date", "2027-01-12")


class UsualMove(unittest.TestCase):
    def test_median_from_close_before_to_close_after(self):
        days = pd.bdate_range("2026-01-01", "2026-12-31")
        close = pd.Series(100.0, index=days)
        dates = ["2026-02-11", "2026-05-13", "2026-08-12", "2026-11-14"]          # the last is a Saturday
        for d, m in zip(dates, (1.10, 0.96, 1.02, 0.94)):
            close[close.index > d] *= m                                           # out after hours: moves the next session
        c = pd.DataFrame({"date": days, "close": close.to_numpy()})
        self.assertEqual(rp.usual_move(c, dates, T), 5.0)                         # 10, 4, 2, 6
        self.assertEqual(rp.usual_move(c, dates + ["2026-11-13"], T), 5.0)        # two meetings a day apart = one result
        self.assertIsNone(rp.usual_move(c, dates[:3], T))


class Weekly(unittest.TestCase):
    ROWS = [row("SBIN", "2027-01-09"), row("TCS", "2027-01-12"), row("HAL", "2027-01-13"), row("M&M", "2027-01-13"),
            row("SKYGOLD", "2027-01-13"), row("AXISBANK", "2027-01-16"), row("CIPLA", "2027-01-18")]
    FNO = {"SBIN", "TCS", "HAL", "M&M", "AXISBANK", "CIPLA"}

    def test_text(self):
        m, = rp.weekly_messages(self.ROWS, D("2027-01-08"), self.FNO, {"HAL"}, {"TCS": 1.6})       # Friday
        self.assertIn("COMING WEEK</b> · 6 companies", m)
        self.assertIn("<b>SAT 9 JAN</b>", m)                       # this weekend is included
        self.assertIn("<b>TUE 12 JAN</b>\n• <b>#TCS</b> · usually moves 1.6%", m)
        self.assertIn("<b>WED 13 JAN</b>\n• <b>#HAL</b> · ⚠️ open pick\n• <b>M&amp;M</b>\n• <b>#SKYGOLD</b> · no options", m)
        self.assertIn("#AXISBANK", m)
        self.assertNotIn("CIPLA", m)                               # the week after

    def test_only_on_the_weeks_last_session(self):
        go = lambda day, rows=self.ROWS: bool(rp.weekly_messages(rows, D(day), self.FNO, set(), {}))
        self.assertFalse(go("2027-01-07"))
        self.assertTrue(go("2027-01-08"))
        self.assertTrue(go("2026-12-24", [row("TCS", "2026-12-30")]))     # Thursday before the Friday holiday
        self.assertFalse(go("2027-01-08", [row("TCS", "2027-01-20")]))    # nothing due: no post

    def test_busy_week_splits_under_the_telegram_limit(self):
        rows = [row(f"LONGNAMECO{i}", f"2027-01-{11 + i % 6}") for i in range(150)]
        ms = rp.weekly_messages(rows, D("2027-01-08"), {r["symbol"] for r in rows}, set(), {r["symbol"]: 4.5 for r in rows})
        self.assertGreater(len(ms), 1)
        self.assertTrue(all(len(m) <= 4096 for m in ms))
        self.assertEqual(sum(m.count("#LONGNAMECO") for m in ms), 150)


class Reminder(unittest.TestCase):
    def days(self, iso, until=D("2027-01-30")):
        """Evenings on which a result on this date is sent, when its date is known all along."""
        out, warned, d = [], [], D("2026-12-21")
        while d < until:
            if rp.nse_calendar.is_trading_day(d):
                due = rp.reminders([row("TCS", iso)], d, warned)
                if due:
                    out.append(d.isoformat())
                    warned += [rp._key(r) for r in due]
            d += rp.timedelta(days=1)
        return out

    def test_two_trading_days_before(self):
        self.assertEqual(self.days("2027-01-14"), ["2027-01-12"])        # Thu result: Tue evening, act Wed
        self.assertEqual(self.days("2027-01-12"), ["2027-01-08"])        # Tue: Fri evening, act Mon
        self.assertEqual(self.days("2027-01-11"), ["2027-01-07"])        # Mon: Thu evening, act Fri
        self.assertEqual(self.days("2027-01-16"), ["2027-01-14"])        # Sat: Thu evening, act Fri
        self.assertEqual(self.days("2027-01-27"), ["2027-01-22"])        # Wed after the Tue 26 Jan holiday: act Mon 25
        self.assertEqual(self.days("2026-12-28"), ["2026-12-23"])        # Mon after a Friday holiday: act Thu 24

    def test_text(self):
        rows = [row("TCS", "2027-01-12"), row("HAL", "2027-01-12"), row("INFY", "2027-01-13")]
        m, = rp.reminder_messages(rows, D("2027-01-08"), {"TCS", "HAL", "INFY"}, {"HAL"}, {"TCS": 1.6})
        self.assertIn("ACT ON MON 11 JAN</b> · 2 companies\nMon 11 Jan is the last full trading day", m)
        self.assertIn("<b>TUE 12 JAN</b>\n• <b>#HAL</b> · ⚠️ open pick\n• <b>#TCS</b> · usually moves 1.6%", m)
        self.assertNotIn("INFY", m)
        self.assertNotIn("LATE", m)

    def test_late_date_is_still_sent_and_marked(self):
        rows = [row("TCS", "2027-01-12"), row("INFY", "2027-01-13")]
        m, = rp.reminder_messages(rows, T, {"TCS", "INFY"}, set(), {}, ["INFY 2027-01-20"])       # Mon; TCS reports tomorrow
        self.assertLess(m.index("#INFY"), m.index("LATE NOTICE"))
        self.assertLess(m.index("LATE NOTICE"), m.index("#TCS"))
        m, = rp.reminder_messages(rows[:1], T, {"TCS"}, set(), {})
        self.assertNotIn("ACT ON", m)
        self.assertEqual(rp.reminder_messages(rows[:1], T, {"TCS"}, set(), {}, ["TCS 2027-01-12"]), [])


class OpenPicks(unittest.TestCase):
    def test_open_picks(self):
        fno = {"positions": {"open": [{"symbol": "A"}]}, "longs": [{"symbol": "B"}], "open_calls": [{"symbol": "C"}],
               "momentum": {"new": [{"symbol": "D"}], "holding": [{"symbol": "E"}], "exits": [{"symbol": "F"}]}}
        ipo = {"telegram": {"posted": {"G": "2027-01-01"}}, "open": [{"symbol": "G"}, {"symbol": "H"}]}
        self.assertEqual(rp.open_picks(fno, ipo), set("ABCDEG"))
        self.assertEqual(rp.open_picks(None, None), set())


class Sending(unittest.TestCase):
    K = ["TCS 2027-01-12"]

    def test_once_a_day(self):
        sent = []
        send = lambda m: sent.append(m) or True
        s = rp.post({}, ["one"], self.K, T, send, True)
        s = rp.post(s, ["one"], self.K, T, send, True)
        self.assertEqual((sent, s), (["one"], {"date": "2027-01-11", "warned": self.K}))
        s = rp.post(s, ["two"], ["INFY 2027-01-14"], D("2027-01-13"), send, True)
        self.assertEqual((sent, s["warned"]), (["one", "two"], ["INFY 2027-01-14"]))      # past results are dropped

    def test_failed_part_is_retried_without_repeating(self):
        sent = []
        s = rp.post({"warned": ["OLD 2027-01-12"]}, ["a", "b"], self.K, T, lambda m: m == "a" and (sent.append(m) or True), True)
        self.assertTrue(s["failed"])
        self.assertEqual(s["warned"], ["OLD 2027-01-12"])
        self.assertEqual(fno_gate.results_day(s), "")
        s = rp.post(s, ["a", "b"], self.K, T, lambda m: sent.append(m) or True, True)
        self.assertEqual((sent, s["warned"]), (["a", "b"], ["OLD 2027-01-12"] + self.K))
        self.assertEqual(fno_gate.results_day(s), "2027-01-11")

    def test_off_sends_nothing(self):
        s = rp.post({}, ["a"], self.K, T, lambda m: self.fail("sent"), False)
        self.assertEqual(s, {"date": "2027-01-11", "warned": []})
        self.assertFalse(rp.telegram_on())

    def test_gate(self):
        p = {"as_of": "2027-01-11", "telegram_sent": True, "calls_sent": True}
        at = lambda s: datetime.fromisoformat(s).replace(tzinfo=fno_gate.IST)
        go = lambda when, done, job="both": fno_gate.decide(job, False, at(when), p, file_out=lambda u: False, results_date=done)["results"]
        self.assertTrue(go("2027-01-11T17:35", "2027-01-08"))
        self.assertTrue(go("2027-01-11T17:35", ""))
        self.assertFalse(go("2027-01-11T17:35", "2027-01-11"))
        self.assertFalse(go("2027-01-11T12:00", "2027-01-08"))
        self.assertFalse(go("2027-01-11T19:20", "2027-01-08", "calls"))
        self.assertFalse(go("2026-12-25T17:35", "2026-12-24"))           # market holiday
        self.assertNotIn("results_date", fno_gate.decide("both", False, at("2027-01-11T17:35"), p, file_out=lambda u: False))


if __name__ == "__main__":
    unittest.main()
