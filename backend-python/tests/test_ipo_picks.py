"""IPO rule, message and posting record. No network, nothing is sent."""
import os
import sys
import unittest
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from app import ipo_rules, nse_calendar  # noqa: E402
import fno_gate  # noqa: E402
import fno_picks  # noqa: E402
import ipo_picks  # noqa: E402


def frame(closes, start="2026-08-03", spread=2.0, first_vol=5_000_000):
    """Daily rows whose open is the previous close."""
    d, days = date.fromisoformat(start), []
    while len(days) < len(closes):
        if nse_calendar.is_trading_day(d):
            days.append(d)
        d += timedelta(days=1)
    c = np.array(closes, float)
    o = np.r_[c[0], c[:-1]]
    v = np.full(len(c), 500_000.0)
    v[0] = first_vol
    return pd.DataFrame({"date": days, "open": o, "high": np.maximum(o, c) + spread, "low": np.minimum(o, c) - spread,
                         "close": c, "volume": v})


BASE = [100, 104, 101, 98, 96, 97, 99, 98, 97, 98, 99, 100, 99, 98, 99, 100]    # high 106, low 94
INFO = {"ABC": {"name": "ABC & Co Limited", "listed": date(2026, 8, 3), "series": "EQ"}}


class Rule(unittest.TestCase):
    def test_base_then_watch_then_buy_on_first_close_above(self):
        self.assertEqual(ipo_rules.replay(frame(BASE[:10]))["status"], "BASE")
        r = ipo_rules.replay(frame(BASE + [101, 105.9]))              # high is above 106, close is not
        self.assertEqual((r["status"], r["base_high"], r["base_low"]), ("WATCH", 106, 94))
        r = ipo_rules.replay(frame(BASE + [101, 105.9, 108]))
        self.assertEqual((r["status"], r["stop"]), ("BUY", 94))

    def test_buys_next_open_and_stops_at_base_low(self):
        r = ipo_rules.replay(frame(BASE + [108, 109, 100, 92]))
        self.assertEqual((r["status"], r["why"], r["entry"], r["exit_px"]), ("CLOSED", "stop", 108, 94))

    def test_half_at_80_then_rest_at_100(self):
        f = frame(BASE + [110, 150, 197, 205])                        # entry 110: targets 198 and 220
        r = ipo_rules.replay(f)
        self.assertTrue(r["half_sold"])
        self.assertEqual([e["what"] for e in r["events"]], ["half"])
        r = ipo_rules.replay(frame(BASE + [110, 150, 197, 205, 219]))
        self.assertEqual((r["status"], r["why"]), ("CLOSED", "target"))
        self.assertAlmostEqual(r["ret_pct"], 90.0, places=3)

    def test_doji_month_raises_stop_from_the_next_session_and_never_lowers_it(self):
        sep = [110, 112, 125, 124, 111, 112] + [112] * 16             # Sept: opens ~110, ends ~112, wide range
        f = frame(BASE + [101, 102, 103, 104] + sep)
        last = f.date.iloc[-1]
        self.assertEqual((last.month, nse_calendar.next_session(last).month), (9, 10))
        r = ipo_rules.replay(f)
        self.assertEqual(r["events"][-1]["what"], "raise")
        low = f[f.date.map(lambda x: x.month) == 9].low.min()
        self.assertAlmostEqual(r["stop"], low - ipo_rules.TICK)
        before = ipo_rules.replay(f.iloc[:-1])                        # month not over: nothing raised yet
        self.assertEqual((before["events"], before["stop"]), ([], 94))

    def test_untradable_and_not_an_ipo(self):
        thin = frame(BASE + [108])
        thin["volume"] /= 100
        self.assertEqual(ipo_rules.replay(thin)["status"], "SKIPPED")
        flat = frame(BASE + [108], first_vol=600_000)
        self.assertEqual(ipo_rules.scan({"ABC": flat}, INFO, flat.date.iloc[-1]), [])

    def test_real_ipo_kept_when_many_companies_list_the_same_day(self):
        names = ["ABC", "OLD1", "OLD2", "OLD3", "OLD4", "OLD5"]
        info = {s: {"name": s, "listed": date(2026, 8, 3), "series": "EQ"} for s in names}
        old = frame(BASE + [101])                                     # Rs 50 crore on day one
        frames = {s: old for s in names} | {"ABC": frame(BASE + [101], first_vol=20_000_000)}    # Rs 200 crore
        self.assertEqual([r["symbol"] for r in ipo_rules.scan(frames, info, old.date.iloc[-1])], ["ABC"])

    def test_posted_pick_survives_a_later_split(self):
        f = frame(BASE + [108, 109, 110])
        f[["open", "high", "low", "close"]] /= 10                     # adjusted price is now under ₹20
        self.assertEqual(ipo_rules.replay(f)["status"], "SKIPPED")
        self.assertEqual(ipo_rules.scan({"ABC": f}, INFO, f.date.iloc[-1], {"ABC"})[0]["status"], "OPEN")


class Posts(unittest.TestCase):
    def day(self, closes, prev=None, enabled=True, ok=True, hour=18):
        posted = ((prev or {}).get("telegram") or {}).get("posted") or {}
        f = frame(closes)
        p = ipo_picks.compute({"ABC": f}, INFO, posted)
        now = datetime.combine(f.date.iloc[-1], datetime.min.time(), fno_picks.IST).replace(hour=hour)
        sent = []
        return ipo_picks.post(p, prev, lambda m: sent.append(m) or ok, now, enabled), sent

    def test_off_by_default_and_never_sends(self):
        os.environ.pop("IPO_TELEGRAM", None)
        self.assertFalse(ipo_picks.telegram_on())
        p, sent = self.day(BASE + [108], enabled=False)
        self.assertEqual((sent, p["telegram"]["posted"], len(p["buys"])), ([], {}, 1))

    def test_buy_post_once_then_sell(self):
        p, sent = self.day(BASE + [108])
        self.assertEqual(len(sent), 1)
        for x in ("BUY", "#ABC", "ABC &amp; Co Limited", "SL ₹94.00", "₹194", "₹216"):
            self.assertIn(x, sent[0])
        self.assertLess(len(sent[0]), 4096)
        _, again = self.day(BASE + [108], prev=p)
        self.assertEqual(again, [])
        p, quiet = self.day(BASE + [108, 109], prev=p)
        self.assertEqual(quiet, [])
        p, sent = self.day(BASE + [108, 109, 92], prev=p)
        self.assertIn("SELL", sent[0])
        self.assertIn("stop-loss hit", sent[0])
        _, after = self.day(BASE + [108, 109, 92, 91], prev=p)
        self.assertEqual(after, [])

    def test_never_posts_a_sell_for_a_buy_we_did_not_post(self):
        p, _ = self.day(BASE + [108], enabled=False)
        _, sent = self.day(BASE + [108, 109, 92], prev=p)
        self.assertEqual(sent, [])

    def test_only_posted_buys_are_listed_as_open_or_closed(self):
        for closes, key in ((BASE + [108, 109], "open"), (BASE + [108, 109, 92], "closed")):
            f = frame(closes)
            self.assertEqual(ipo_picks.compute({"ABC": f}, INFO)[key], [])
            self.assertEqual([r["symbol"] for r in ipo_picks.compute({"ABC": f}, INFO, {"ABC"})[key]], ["ABC"])

    def test_missed_evening_still_gets_its_sell(self):
        p, _ = self.day(BASE + [108])
        _, sent = self.day(BASE + [108, 109, 92, 91], prev=p)
        self.assertIn("stop-loss hit", sent[0])

    def test_failed_send_is_retried(self):
        p, _ = self.day(BASE + [108], ok=False)
        self.assertEqual(p["telegram"], {"posted": {}})
        self.assertEqual(fno_gate.ipo_date(p), "")            # so tonight's next run tries again
        q, sent = self.day(BASE + [108], prev=p)
        self.assertEqual(len(sent), 1)
        self.assertEqual(fno_gate.ipo_date(q), q["as_of"])

    def test_first_target_post(self):
        p, _ = self.day(BASE + [110])
        p, sent = self.day(BASE + [110, 150, 197, 205], prev=p)
        self.assertIn("first target reached", sent[0])
        self.assertNotIn("BUY", sent[0])


class Gate(unittest.TestCase):
    DONE = {"as_of": "2026-12-21", "telegram_sent": True, "calls_sent": True}

    def test_ipo_runs_when_its_list_is_old_even_if_the_main_post_is_out(self):
        now = datetime(2026, 12, 21, 19, 20, tzinfo=fno_gate.IST)
        d = lambda x, out=True, job="both": fno_gate.decide(job, False, now, self.DONE, file_out=lambda u: out, ipo_as_of=x)
        self.assertEqual((d("2026-12-18")["ipo"], d("2026-12-18")["picks"], d("2026-12-18")["any"]), (True, False, True))
        self.assertTrue(d("")["ipo"])
        self.assertFalse(d("2026-12-21")["any"])
        self.assertFalse(d("2026-12-18", out=False)["ipo"])
        self.assertFalse(d("2026-12-18", job="calls")["ipo"])


if __name__ == "__main__":
    unittest.main()
