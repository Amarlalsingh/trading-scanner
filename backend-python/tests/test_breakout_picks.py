"""Weekly breakout rule, message, posting record and gate. No network, nothing is sent."""
import os
import sys
import unittest
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from app import nse_calendar, weekly_breakouts as wb  # noqa: E402
import breakout_picks as bp  # noqa: E402
import fno_gate  # noqa: E402


def days_from(start, n):
    d, out = date.fromisoformat(start), []
    while len(out) < n:
        if nse_calendar.is_trading_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def frame(closes, start="2025-06-02", vol=200_000.0):
    c = np.array(closes, float)
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"date": days_from(start, len(c)), "open": o, "high": np.maximum(o, c) * 1.01,
                         "low": np.minimum(o, c) * 0.99, "close": c, "volume": np.full(len(c), vol)})


class Rule(unittest.TestCase):
    def test_weekly_groups_monday_to_friday(self):
        w = wb.weekly(frame(range(100, 109), start="2026-12-14"))      # 14-18 Dec, then 21-24 Dec (25th is a holiday)
        self.assertEqual([d.date() for d in w.index], [date(2026, 12, 18), date(2026, 12, 24)])
        self.assertEqual(list(w["close"]), [104, 108])
        self.assertTrue(bp.week_end(date(2026, 12, 24)) and bp.week_end(date(2026, 12, 18)))
        self.assertFalse(bp.week_end(date(2026, 12, 17)))

    def test_breakout_only_on_the_first_week_above_the_52_week_high(self):
        c = [100 + (i % 5) for i in range(300)] + [120] * 10
        flags = wb.breakout_flags(wb.weekly(frame(c)))
        self.assertEqual(int(flags.sum()), 1)
        self.assertTrue(flags[flags].index[0] >= pd.Timestamp(frame(c)["date"].iloc[300]))

    def test_replay_stop_at_the_breakout_week_low_on_a_weekly_close(self):
        f = frame([100] * 5 + [96] * 5 + [90] * 5, start="2026-11-02")  # signal week 2-6 Nov, low 99
        t = wb.replay(f, date(2026, 11, 6))
        self.assertEqual((t["entry_date"], t["entry"]), (date(2026, 11, 9), 100.0))
        self.assertEqual((t["status"], t["why"], t["sell_week"]), ("SOLD", "stop", date(2026, 11, 13)))
        self.assertEqual(t["exit_date"], date(2026, 11, 16))

    def test_replay_trails_15_percent_under_the_best_weekly_close_and_never_lowers_it(self):
        c = [100] * 5 + [120] * 5 + [140] * 5 + [130] * 5 + [125] * 5
        t = wb.replay(frame(c, start="2026-08-03"), date(2026, 8, 7))
        self.assertEqual(t["status"], "OPEN")
        self.assertAlmostEqual(t["level"], 0.85 * 140)
        t = wb.replay(frame(c + [118] * 5, start="2026-08-03"), date(2026, 8, 7))
        self.assertEqual((t["status"], t["why"]), ("SELL", "trail"))    # no session after that week yet


class Message(unittest.TestCase):
    P = {"as_of": "2026-12-18", "for_session": "2026-12-21", "week_end": True, "found": 23,
         "buys": [{"symbol": "ACE", "close": 1326.0, "stop": 1102.0}],
         "open": [{"symbol": "M&M_X", "level": 90.0, "prev_level": 85.0, "close": 100.0}],
         "sell": [{"symbol": "BEML", "ret_pct": -6.2, "close": 2200.0, "level": 2250.0, "why": "stop"}]}

    def test_post_is_self_contained_and_has_no_backtest_figures(self):
        m = "\n".join(bp.build_messages(self.P))
        for s in ("WEEKLY BREAKOUTS · MON 21 DEC", "#ACE", "exit below ₹1,102", "1 of 23", "SELL", "#BEML",
                  "−6.2%", "HOLDING", "⬆️", "week's last close", "not investment advice"):
            self.assertIn(s, m)
        self.assertIn("M&amp;M_X", m)
        self.assertNotIn("CAGR", m)
        self.assertNotIn("a year", m)
        self.assertEqual(bp.build_messages({**self.P, "buys": [], "open": [], "sell": []}), [])


class Post(unittest.TestCase):
    NOW = datetime(2026, 12, 18, 19, 0, tzinfo=bp.fp.IST)

    def payload(self, **k):
        return {**Message.P, "open": [], "sell": [], **k}

    def test_records_buys_once_and_drops_sold(self):
        sent = []
        prev = {"telegram": {"posted": {"BEML": "2026-11-06"}, "closed": [], "last_as_of": "2026-12-11"}}
        p = bp.post(self.payload(sell=Message.P["sell"]), prev, lambda m: sent.append(m) or True, self.NOW, True)
        self.assertEqual(p["telegram"]["posted"], {"ACE": "2026-12-18"})
        self.assertEqual(p["telegram"]["closed"][0]["symbol"], "BEML")
        self.assertEqual(len(sent), 1)
        again = bp.post(self.payload(), p, lambda m: sent.append(m) or True, self.NOW, True)
        self.assertEqual(len(sent), 1)
        self.assertEqual(again["telegram"]["posted"], {"ACE": "2026-12-18"})

    def test_off_midweek_failed_or_stale_sends_nothing_new(self):
        sent = []
        self.assertEqual(bp.post(self.payload(), None, sent.append, self.NOW, False)["telegram"]["posted"], {})
        bp.post(self.payload(week_end=False), None, sent.append, self.NOW, True)
        bp.post(self.payload(), None, sent.append, self.NOW + timedelta(days=9), True)
        self.assertEqual(sent, [])
        p = bp.post(self.payload(), None, lambda m: False, self.NOW, True)
        self.assertTrue(p["telegram_failed"])
        self.assertEqual(p["telegram"]["posted"], {})

    def test_late_post_says_so(self):
        p = bp.post(self.payload(), None, lambda m: True, datetime(2026, 12, 21, 10, 0, tzinfo=bp.fp.IST), True)
        self.assertTrue(p["late"])
        self.assertIn("sent late", bp.build_messages(p)[0])


class Gate(unittest.TestCase):
    DONE = {"as_of": "2026-12-18", "telegram_sent": True, "calls_sent": True}

    def test_due_on_the_weeks_last_trading_evening_only(self):
        at = lambda s: datetime.fromisoformat(s).replace(tzinfo=fno_gate.IST)
        d = lambda when, done, out=True: fno_gate.decide("both", False, at(when), self.DONE, file_out=lambda u: out,
                                                         breakout_as_of=done)
        self.assertTrue(d("2026-12-18T19:00", "2026-12-11")["breakout"])
        self.assertTrue(d("2026-12-18T19:00", "")["breakout"])
        self.assertFalse(d("2026-12-18T19:00", "2026-12-18")["breakout"])
        self.assertFalse(d("2026-12-18T19:00", "2026-12-11", out=False)["breakout"])
        self.assertFalse(d("2026-12-17T19:00", "2026-12-11")["breakout"])          # Thursday
        self.assertTrue(d("2026-12-19T11:00", "2026-12-11")["breakout"])           # Saturday catch-up
        self.assertTrue(d("2026-12-25T13:00", "2026-12-18")["breakout"])           # Thu 24th ends the week
        self.assertNotIn("breakout_as_of", d("2026-12-18T19:00", "2026-12-11"))


if __name__ == "__main__":
    unittest.main()
