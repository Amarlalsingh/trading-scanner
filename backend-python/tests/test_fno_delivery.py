"""Checks for the evening F&O post: trading calendar, call picking and its log, message text, and when publish()
sends, the workflow gate and the option post. Nothing here talks to Telegram, R2 or NSE.

    cd backend-python && python -m unittest tests.test_fno_delivery -v
"""
from __future__ import annotations

import os
import sys
import types
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHANNEL_ID", "R2_ACCESS_KEY_ID"):
    os.environ.pop(k, None)

from app import fno_options, fno_setups, nse_calendar  # noqa: E402
import fno_picks  # noqa: E402

D = date.fromisoformat


class Calendar(unittest.TestCase):
    def test_christmas_week(self):
        self.assertFalse(nse_calendar.is_trading_day(D("2026-12-25")))
        self.assertEqual(nse_calendar.next_session(D("2026-12-24")), D("2026-12-28"))
        self.assertTrue(nse_calendar.is_week_last_session(D("2026-12-24")))
        self.assertFalse(nse_calendar.is_week_last_session(D("2026-12-23")))
        self.assertEqual(nse_calendar.minus_sessions(D("2026-12-29"), 2), D("2026-12-24"))

    def test_plain_weeks(self):
        self.assertEqual(nse_calendar.next_session(D("2026-12-18")), D("2026-12-21"))
        self.assertTrue(nse_calendar.is_week_last_session(D("2026-12-18")))
        self.assertEqual(nse_calendar.next_session(D("2027-01-25")), D("2027-01-27"))   # Republic Day

    def test_payload_next_session(self):
        self.assertEqual(fno_picks._next_session(D("2026-12-24")), D("2026-12-28"))


def _frame(end: str, n: int = 400) -> pd.DataFrame:
    days, d = [], D(end)
    while len(days) < n:
        if nse_calendar.is_trading_day(d):
            days.append(d)
        d -= timedelta(days=1)
    days = days[::-1]
    c = np.r_[np.linspace(100, 80, n // 2), np.linspace(80, 200, n - n // 2)]   # dip, then an uptrend RSI enters
    return pd.DataFrame({"date": pd.to_datetime(days), "open": c, "high": c * 1.01, "low": c * 0.99, "close": c,
                         "volume": 1e6})


class WeeklyBars(unittest.TestCase):
    def test_thursday_before_holiday_closes_the_week(self):
        w = fno_setups.weekly_bars(_frame("2026-12-24"))
        d = _frame("2026-12-24")
        self.assertEqual(d.date.iloc[int(w.end.iloc[-1])].date(), D("2026-12-24"))

    def test_midweek_is_not_a_week(self):
        d = _frame("2026-12-23")
        w = fno_setups.weekly_bars(d)
        self.assertEqual(d.date.iloc[int(w.end.iloc[-1])].date(), D("2026-12-18"))

    def test_monday_after_holiday_week_is_not_fresh_again(self):
        st = fno_setups.momentum_state(_frame("2026-12-28", 900))
        self.assertIsNotNone(st)
        self.assertEqual(st["week_ending"], "2026-12-24")
        self.assertFalse(st["fresh"])
        self.assertTrue(fno_setups.momentum_state(_frame("2026-12-24", 900))["fresh"])


def _chain(symbol="ABC", close=1000.0, bhav="2026-12-21"):
    rows = []
    for exp in ("2026-12-29", "2027-01-25"):
        for k in range(900, 1200, 20):
            prem = max(close - k, 0) + 30 * (1.5 if exp > "2027" else 1)
            rows.append({"symbol": symbol, "expiry": D(exp), "strike": float(k), "close": prem, "settle": prem,
                         "vol": 0 if k == 1060 else 100, "oi": 500, "lot": 500, "underlying": close,
                         "bhav_date": D(bhav)})
    return pd.DataFrame(rows)


class Calls(unittest.TestCase):
    def test_pick_skips_near_expiry_and_dead_strikes(self):
        c = fno_options.pick_call(_chain(), "ABC", 1000.0, D("2026-12-21"), stock_sl=930.0)
        self.assertEqual(c["expiry"], "2027-01-25")            # Dec 29 is under 15 days away
        self.assertEqual(c["strike"], 1040.0)                  # 1060 (nearest 5%) has no volume; 1040 is next
        self.assertGreaterEqual(c["otm_pct"], 3)
        self.assertEqual(c["sell_by"], "2027-01-21")           # 2 sessions before expiry, skipping the weekend
        self.assertTrue(c["sl_premium"] is None or 0 < c["sl_premium"] < c["premium"])

    def test_only_same_day_file(self):
        with mock.patch.object(fno_options, "_fetch_one", return_value=None) as f:
            self.assertIsNone(fno_options.fetch_calls(D("2026-12-21"), wait_min=0))
            f.assert_called_once_with(D("2026-12-21"))
        longs = [{"symbol": "ABC", "rank": 1, "plan": {"entry": 1000, "stop": 930}, "context": {"close": 1000}}]
        with mock.patch.object(fno_options, "fetch_calls", return_value=None):
            self.assertEqual(fno_options.calls_for(longs, D("2026-12-21")), ([], "file_missing"))
        self.assertEqual(fno_options.calls_for([], D("2026-12-21")), ([], "no_buys"))

    def test_log_sells_with_stock_and_before_expiry(self):
        log = [{"symbol": "ABC", "expiry": "2027-01-25", "sell_by": "2027-01-21", "status": "OPEN", "contract": "x"},
               {"symbol": "XYZ", "expiry": "2026-12-29", "sell_by": "2026-12-24", "status": "OPEN", "contract": "y"},
               {"symbol": "QQQ", "expiry": "2027-01-25", "sell_by": "2027-01-21", "status": "OPEN", "contract": "z"}]
        payload = {"as_of": "2026-12-23", "for_session": "2026-12-24",
                   "positions": {"sell": [], "stopped": [{"symbol": "ABC"}]},
                   "calls": [{"symbol": "QQQ", "expiry": "2027-01-25"}, {"symbol": "NEW", "expiry": "2027-01-25"}]}
        log, alerts = fno_options.update_log(log, payload)
        self.assertEqual([e["symbol"] for e in alerts["with_stock"]], ["ABC"])
        self.assertEqual([e["symbol"] for e in alerts["expiring"]], ["XYZ"])
        self.assertEqual(sorted(e["symbol"] for e in log if e["status"] == "OPEN"), ["NEW", "QQQ"])


def _payload(**kw):
    p = {"as_of": "2026-12-24", "for_session": "2026-12-28", "longs": [
            {"symbol": "ABC", "rank": 1, "plan": {"entry": 1000.0, "stop": 930.0}, "context": {"close": 1000.0}}],
         "positions": {"sell": [], "stopped": [{"symbol": "OLD", "gain_pct": -0.04}], "open": [], "closed": []},
         "momentum": {"fresh": False, "new": [], "exits": [], "holding": []},
         "calls": [], "calls_status": "pending", "shorts": [], "telegram_sent": False}
    p.update(kw)
    return p


class Messages(unittest.TestCase):
    def test_header_names_the_real_next_session(self):
        m = fno_picks.build_messages(_payload())
        self.assertIn("MON 28 DEC", m[0])
        self.assertIn("act at the 9:15 am open", m[0])
        self.assertNotIn("−0", m[0])
        self.assertTrue(all(len(x) < 4096 for x in m))

    def test_late_header(self):
        m = fno_picks.build_messages(_payload(late=True))
        self.assertIn("sent late", m[0])
        self.assertIn("Thu 24 Dec", m[0])
        self.assertNotIn("act at the 9:15 am open", m[0])

    def test_nothing_to_do(self):
        m = fno_picks.build_messages(_payload(longs=[], positions={"sell": [], "stopped": [], "open": [], "closed": []}))
        self.assertIn("Nothing to do on Monday", m[0])


class Publish(unittest.TestCase):
    """publish() flags late posts and keeps the option post's state when the main post is recomputed."""

    def run_publish(self, payload, now_ist, prev=None, force=False):
        stub = types.SimpleNamespace(ACCESS_KEY="x" if prev else None, upload_cache_version=lambda: None)
        sent, put = [], {}
        with mock.patch.dict(sys.modules, {"app.r2_storage": stub}), \
             mock.patch.object(fno_picks, "_now_ist", return_value=now_ist), \
             mock.patch.object(fno_picks, "_r2_get_json", side_effect=lambda k: prev if k == fno_picks.LATEST_KEY else None), \
             mock.patch.object(fno_picks, "_r2_put_json", side_effect=lambda k, d: put.__setitem__(k, d)), \
             mock.patch.object(fno_picks, "date", wraps=date) as dt, \
             mock.patch.object(fno_picks, "send_telegram", side_effect=lambda p: sent.append(p) or True):
            dt.today.return_value = now_ist.date()
            dt.fromisoformat = date.fromisoformat
            out = fno_picks.publish(payload, force_telegram=force)
        return out, sent, put

    def at(self, s):
        return datetime.fromisoformat(s).replace(tzinfo=fno_picks.IST)

    def test_late_flag(self):
        p = _payload(as_of="2026-12-21", for_session="2026-12-22")
        _, sent, _ = self.run_publish(dict(p), self.at("2026-12-22T10:40"))
        self.assertTrue(sent[0]["late"])
        _, sent, _ = self.run_publish(dict(p), self.at("2026-12-21T17:40"))
        self.assertFalse(sent[0]["late"])

    def test_rerun_keeps_option_state(self):
        prev = _payload(as_of="2026-12-21", for_session="2026-12-22", telegram_sent=True, calls_sent=True,
                        calls=[{"symbol": "ABC"}], calls_status="ok")
        out, sent, put = self.run_publish(_payload(as_of="2026-12-21", for_session="2026-12-22"), self.at("2026-12-21T22:30"), prev)
        self.assertEqual(sent, [])                                   # main post not sent twice
        self.assertTrue(out["calls_sent"])
        self.assertEqual(put[fno_picks.LATEST_KEY]["calls"], [{"symbol": "ABC"}])

    def test_rerun_of_old_format_post_never_gets_option_post(self):
        # 20 Dec 2026: a rerun of Friday's picks (published before the option post existed) reset them
        # to "pending", and the option post went out on a Sunday.
        prev = _payload(as_of="2026-12-18", for_session="2026-12-21", telegram_sent=True)
        for k in fno_picks.CALL_KEYS:
            prev.pop(k, None)
        out, sent, put = self.run_publish(_payload(as_of="2026-12-18", for_session="2026-12-21"),
                                          self.at("2026-12-20T20:15"), prev)
        self.assertEqual(sent, [])
        self.assertEqual(put[fno_picks.LATEST_KEY]["calls_status"], "legacy")
        self.assertIn("handled", fno_calls_post.should_run(put[fno_picks.LATEST_KEY], self.at("2026-12-20T20:16")))


class PostedOnly(unittest.TestCase):
    """Only BUYs that went out on Telegram are held, sold or listed."""

    def daily(self, closes, start="2026-11-02"):
        d, days = D(start), []
        while len(days) < len(closes):
            if nse_calendar.is_trading_day(d):
                days.append(d)
            d += timedelta(days=1)
        c = np.array(closes, float)
        return pd.DataFrame({"date": pd.to_datetime(days), "open": c, "high": c + 1, "low": c - 1, "close": c})

    def test_no_position_without_a_posted_buy(self):
        f = self.daily([100] * 15 + [105, 110, 90])
        self.assertEqual(fno_setups.track_buys({"ABC": f}, {}), [])
        day = f.date.iloc[14].date().isoformat()
        p, = fno_setups.track_buys({"ABC": f}, {"ABC": [day]})
        self.assertEqual((p["status"], p["pick_date"], p["entry"], p["stop"]), ("STOPPED", day, 105, 99))

    def test_buy_posted_today_is_not_a_position_yet_and_a_second_post_is_a_repeat(self):
        f = self.daily([100] * 15 + [105, 106, 107])
        iso = [x.date().isoformat() for x in f.date]
        self.assertEqual(fno_setups.track_buys({"ABC": f}, {"ABC": [iso[-1]]}), [])
        p, = fno_setups.track_buys({"ABC": f}, {"ABC": [iso[14], iso[16]]})
        self.assertEqual((p["status"], p["times"], p["entry"]), ("OPEN", 2, 105))

    def test_weekly_hold_and_exit_need_a_posted_buy(self):
        up = [100 + (i % 2) for i in range(200)] + [100 + 2 * i for i in range(1, 31)]
        f = self.daily(up, "2026-01-01")
        never = types.SimpleNamespace(has=lambda s, d: True, rank=lambda s, d: 1)
        f["mom12"] = 0.1
        w = fno_setups.weekly_bars(f)
        r = fno_setups.weekly_rsi(w.close.to_numpy(float))
        i = next(k for k in range(1, len(r)) if r[k] > 70 >= r[k - 1])
        self.assertLess(i, len(w) - 1)
        week = f.date.iloc[int(w.end.iloc[i])].date().isoformat()
        out = fno_setups.weekly_momentum({"ABC": f}, never, {})
        self.assertEqual((out["new"], out["holding"], out["exits"]), ([], [], []))
        out = fno_setups.weekly_momentum({"ABC": f}, never, {"ABC": [week]})
        self.assertEqual([x["symbol"] for x in out["holding"]], ["ABC"])

    def test_record_of_a_sent_post(self):
        p = _payload(as_of="2026-12-24", momentum={"fresh": True, "week_ending": "2026-12-24", "new": [{"symbol": "XYZ"}]})
        got = fno_picks.add_posted({"swing": {"ABC": ["2026-12-01"]}, "long": {}}, p)
        self.assertEqual(got.pop("since"), "2026-12-24")
        self.assertEqual(got, {"swing": {"ABC": ["2026-12-01", "2026-12-24"]}, "long": {"XYZ": ["2026-12-24"]}})
        self.assertEqual(fno_picks.add_posted(got, p), got)
        p["momentum"]["fresh"] = False                               # midweek: last week's buys are not posted again
        self.assertEqual(fno_picks.add_posted({"swing": {}, "long": {}}, p)["long"], {})

    def test_open_picks_are_only_mentioned_when_there_are_some(self):
        none = {"sell": [], "stopped": [], "open": [], "closed": []}
        for longs in (_payload()["longs"], []):
            self.assertNotIn("open picks", "\n".join(fno_picks.build_messages(_payload(positions=none, longs=longs))))
        m = fno_picks.build_messages(_payload(positions={**none, "open": [{"symbol": "OLD", "gain_pct": 1.0}]}))
        self.assertIn("open picks: hold", m[0])

    def test_failed_read_of_the_record_stops_the_run(self):
        def boom(**k):
            raise RuntimeError("R2 down")
        stub = types.SimpleNamespace(ACCESS_KEY="x", BUCKET="b", get_r2_client=lambda: types.SimpleNamespace(get_object=boom))
        with mock.patch.dict(sys.modules, {"app.r2_storage": stub}), self.assertRaises(RuntimeError):
            fno_picks.load_posted()


import fno_gate  # noqa: E402
import fno_calls_post  # noqa: E402


class Gate(unittest.TestCase):
    def at(self, s):
        return datetime.fromisoformat(s).replace(tzinfo=fno_gate.IST)

    def test_picks_waits_for_the_stock_file_without_sleeping(self):
        old = {"as_of": "2026-12-18", "telegram_sent": True, "calls_sent": True}
        d = fno_gate.decide("picks", False, self.at("2026-12-21T17:35"), old, file_out=lambda u: False)
        self.assertFalse(d["any"])
        d = fno_gate.decide("picks", False, self.at("2026-12-21T17:35"), old, file_out=lambda u: True)
        self.assertTrue(d["picks"])
        d = fno_gate.decide("picks", False, self.at("2026-12-21T15:00"), old, file_out=lambda u: True)
        self.assertFalse(d["picks"])                                  # before 4:40 pm: Friday's post is out

    def test_calls_need_main_post_and_fo_file(self):
        p = {"as_of": "2026-12-21", "telegram_sent": True, "calls_sent": False, "calls_status": "pending"}
        fo_only = lambda u: "_FO_" in u
        d = fno_gate.decide("both", False, self.at("2026-12-21T19:20"), p, file_out=fo_only)
        self.assertEqual((d["picks"], d["calls"]), (False, True))
        d = fno_gate.decide("both", False, self.at("2026-12-21T19:20"), p, file_out=lambda u: False)
        self.assertFalse(d["any"])
        d = fno_gate.decide("calls", False, self.at("2026-12-21T19:20"), dict(p, calls_sent=True), file_out=fo_only)
        self.assertFalse(d["calls"])
        d = fno_gate.decide("calls", False, self.at("2026-12-22T09:05"), p, file_out=fo_only)
        self.assertFalse(d["calls"])                                  # past 9 am on the act day

    def test_both_does_picks_then_calls_when_main_post_missing(self):
        old = {"as_of": "2026-12-18", "telegram_sent": True, "calls_sent": True}
        d = fno_gate.decide("both", False, self.at("2026-12-21T19:20"), old, file_out=lambda u: True)
        self.assertEqual((d["picks"], d["calls"]), (True, True))

    def test_old_payload_never_gets_an_option_post(self):
        p = {"as_of": "2026-12-18", "telegram_sent": True}            # made before the option post existed
        d = fno_gate.decide("both", False, self.at("2026-12-20T12:00"), p, file_out=lambda u: True)
        self.assertFalse(d["any"])
        self.assertIn("already handled", fno_calls_post.should_run(dict(p, for_session="2026-12-21"), self.at("2026-12-20T12:00")))

    def test_holiday(self):
        p = {"as_of": "2026-12-24", "telegram_sent": True, "calls_sent": True}
        d = fno_gate.decide("both", False, self.at("2026-12-25T19:20"), p, file_out=lambda u: True)
        self.assertFalse(d["any"])


class OptionPost(unittest.TestCase):
    def at(self, s):
        return datetime.fromisoformat(s).replace(tzinfo=fno_picks.IST)

    CALL = {"symbol": "ABC", "strike": 1040.0, "expiry": "2027-01-25", "contract": "ABC 1040 CE 25 Jan", "premium": 31.5,
            "lot": 500, "lot_cost": 15750, "sell_by": "2027-01-21", "sl_premium": 9.4}

    def test_posts_once_and_logs(self):
        p = _payload(as_of="2026-12-21", for_session="2026-12-22", telegram_sent=True)
        with mock.patch.object(fno_options, "calls_for", return_value=([dict(self.CALL)], "ok")):
            p, log, msg = fno_calls_post.run(p, self.at("2026-12-21T19:30"), send=False, log=[])
        self.assertIn("OPTION · TUE 22 DEC", msg)
        self.assertIn("#ABC 1040 CE", msg)
        self.assertIn("SL ₹9.4", msg)
        self.assertTrue(p["calls_sent"])
        self.assertEqual([e["status"] for e in log], ["OPEN"])
        _, _, msg2 = fno_calls_post.run(p, self.at("2026-12-21T20:30"), send=False, log=log)
        self.assertIsNone(msg2)

    def test_file_missing_retries_later(self):
        p = _payload(as_of="2026-12-21", for_session="2026-12-22", telegram_sent=True)
        with mock.patch.object(fno_options, "calls_for", return_value=([], "file_missing")):
            p, _, msg = fno_calls_post.run(p, self.at("2026-12-21T19:00"), send=False, log=[])
        self.assertIsNone(msg)
        self.assertFalse(p.get("calls_sent"))

    def test_no_main_post_or_too_late(self):
        p = _payload(as_of="2026-12-21", for_session="2026-12-22")
        self.assertIn("not sent", fno_calls_post.should_run(p, self.at("2026-12-21T19:00")))
        p["telegram_sent"] = True
        self.assertIn("too late", fno_calls_post.should_run(p, self.at("2026-12-22T09:00")))

    def test_main_post_mentions_option_post_not_calls(self):
        m = fno_picks.build_messages(_payload())
        self.assertNotIn("CE", m[0])
        self.assertIn("may follow in a second post", m[0])


if __name__ == "__main__":
    unittest.main()
