import os, tempfile, unittest
from datetime import date, datetime

from activity_monitor import uptime as U
from activity_monitor.store import Store

H = 3_600_000


def ms(y, m, d, hh=0, mm=0):
    return int(datetime(y, m, d, hh, mm).astimezone().timestamp() * 1000)


class UptimeTests(unittest.TestCase):
    def setUp(self):
        self.st = Store(os.path.join(tempfile.mkdtemp(), "u.sqlite3"))
        self.c = self.st.con

    def boot(self, bid, start, end, kind="shutdown"):
        self.c.execute("INSERT INTO pc_boots VALUES(?,?,?,?)", (bid, start, end, kind))

    def test_daily_sums_all_boots_of_the_day(self):
        self.boot("a", ms(2026, 12, 7, 6), ms(2026, 12, 7, 12))                 # 6 h
        self.boot("b", ms(2026, 12, 7, 16), None, "running")                    # 4 h off, then 6 h until now
        now = ms(2026, 12, 7, 22)
        v = U.build(self.st, "day", date(2026, 12, 7), now)
        self.assertEqual(v.total, 12 * H)

    def test_sleep_is_excluded_idle_is_included(self):
        self.boot("a", ms(2026, 12, 7, 8), None, "running")
        self.c.execute("INSERT INTO pc_sleeps VALUES('a',?,?,'suspend')", (ms(2026, 12, 7, 10), ms(2026, 12, 7, 11)))
        self.c.execute("INSERT INTO transitions(utc_ms,state,reason) VALUES(?,?,?)", (ms(2026, 12, 7, 12), "IDLE", ""))
        v = U.build(self.st, "day", date(2026, 12, 7), ms(2026, 12, 7, 14))
        self.assertEqual(v.total, 5 * H)                                        # 6 h since boot minus 1 h asleep

    def test_current_uptime_resets_on_new_boot_and_skips_sleep(self):
        self.boot("a", ms(2026, 12, 7, 6), ms(2026, 12, 7, 12))
        self.boot("b", ms(2026, 12, 7, 16), None, "running")
        self.c.execute("INSERT INTO pc_sleeps VALUES('b',?,?,'suspend')", (ms(2026, 12, 7, 17), ms(2026, 12, 7, 17, 30)))
        self.assertEqual(U.current_ms(self.st, ms(2026, 12, 7, 18)), 90 * 60_000)   # 2 h since boot - 30 min asleep

    def test_current_uptime_none_without_running_boot(self):
        self.boot("a", ms(2026, 12, 7, 6), ms(2026, 12, 7, 12))
        self.assertIsNone(U.current_ms(self.st, ms(2026, 12, 7, 18)))

    def test_week_has_one_bar_per_day_and_average(self):
        self.boot("a", ms(2026, 12, 7, 8), ms(2026, 12, 7, 12))                 # Monday 4 h
        self.boot("b", ms(2026, 12, 8, 8), ms(2026, 12, 8, 10))                 # Tuesday 2 h
        v = U.build(self.st, "week", date(2026, 12, 8), ms(2026, 12, 8, 20))
        self.assertEqual(len(v.bars), 7)
        self.assertEqual([b.ms for b in v.bars[:2]], [4 * H, 2 * H])
        self.assertEqual(v.total, 6 * H)
        self.assertEqual(v.daily_avg, 3 * H)                                    # 2 elapsed days

    def test_boot_spanning_midnight_splits_between_days(self):
        self.boot("a", ms(2026, 12, 7, 22), ms(2026, 12, 8, 2))
        mon = U.build(self.st, "day", date(2026, 12, 7), ms(2026, 12, 8, 12))
        tue = U.build(self.st, "day", date(2026, 12, 8), ms(2026, 12, 8, 12))
        self.assertEqual((mon.total, tue.total), (2 * H, 2 * H))

    def test_locked_time_is_reported_separately_and_still_counts_as_uptime(self):
        self.boot("a", ms(2026, 12, 7, 8), None, "running")
        self.c.execute("INSERT INTO transitions(utc_ms,state,reason) VALUES(?,?,?)", (ms(2026, 12, 7, 9), "LOCKED", ""))
        self.c.execute("INSERT INTO transitions(utc_ms,state,reason) VALUES(?,?,?)", (ms(2026, 12, 7, 13), "ACTIVE", ""))
        v = U.build(self.st, "day", date(2026, 12, 7), ms(2026, 12, 7, 14))
        self.assertEqual((v.total, v.locked), (6 * H, 4 * H))

    def test_no_history_gives_empty_view(self):
        v = U.build(self.st, "day", date(2026, 12, 7), ms(2026, 12, 7, 12))
        self.assertFalse(v.has_data)
        self.assertEqual(v.total, 0)

    def test_duration_format_always_hours_and_minutes(self):
        from activity_monitor.usage import fmt_duration as f
        m = 60_000
        self.assertEqual([f(620 * m), f(365 * m), f(120 * m), f(45 * m), f(0), f(30_000)],
                         ["10h 20m", "6h 05m", "2h 00m", "0h 45m", "0h 00m", "<1m"])

    def test_view_is_live_only_while_today_is_running(self):
        self.boot("a", ms(2026, 12, 7, 8), None, "running")
        now = ms(2026, 12, 7, 12)
        self.assertTrue(U.build(self.st, "day", date(2026, 12, 7), now).live)
        self.assertFalse(U.build(self.st, "day", date(2026, 12, 6), now).live)


if __name__ == "__main__":
    unittest.main()
