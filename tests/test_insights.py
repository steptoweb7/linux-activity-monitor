import os, sys, tempfile, unittest
from datetime import date, datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from activity_monitor import pc_journal as J, pc_model as PC, prod_model as PM, prod_report as PR, usage
from activity_monitor.store import Store

H = 3_600_000


def ms(y, m, d, hh=0, mm=0):
    return int(datetime(y, m, d, hh, mm).astimezone().timestamp() * 1000)


class Journal(unittest.TestCase):
    def test_end_kind_priority_and_unclean(self):
        k = J.parse_end_kinds([{"_BOOT_ID": "a", "MESSAGE": "System is rebooting."}],
                              [{"_BOOT_ID": "a", "MESSAGE": "Reached target reboot.target - System Reboot."},
                               {"_BOOT_ID": "b", "MESSAGE": "Reached target poweroff.target - System Power Off."}],
                              [{"_BOOT_ID": "c", "MESSAGE": "Sending SIGTERM to remaining processes..."}])
        self.assertEqual(k, {"a": "restart", "b": "shutdown", "c": "shutdown"})

    def test_sleep_pairs_and_open_sleep(self):
        e = lambda t, m, b="x": {"__REALTIME_TIMESTAMP": str(t * 1000), "MESSAGE": m, "_BOOT_ID": b}
        out = J.parse_sleeps([e(1000, "Performing sleep operation 'suspend'..."), e(9000, "System returned from sleep operation 'suspend'."),
                              e(20000, "Performing sleep operation 'hibernate'...")])
        self.assertEqual(out, [("x", 1000, 9000, "suspend"), ("x", 20000, None, "hibernate")])


class Timeline(unittest.TestCase):
    def setUp(self):
        self.st = Store(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
        c = self.st.con
        # boot 1: 08:00-12:00 shutdown; boot 2: 14:00-now(18:00). sleep 15:00-15:30 in boot 2.
        c.execute("INSERT INTO pc_boots VALUES('b1',?,?,'shutdown')", (ms(2026, 12, 1, 8), ms(2026, 12, 1, 12)))
        c.execute("INSERT INTO pc_boots VALUES('b2',?,NULL,'running')", (ms(2026, 12, 1, 14),))
        c.execute("INSERT INTO pc_sleeps VALUES('b2',?,?,'suspend')", (ms(2026, 12, 1, 15), ms(2026, 12, 1, 15, 30)))
        # tracker: stale ACTIVE from boot 1 must not leak into boot 2; boot 2 tracker starts 16:00
        c.execute("INSERT INTO transitions(utc_ms,state,reason) VALUES(?,?,?)", (ms(2026, 12, 1, 9), "ACTIVE", ""))
        c.execute("INSERT INTO transitions(utc_ms,state,reason) VALUES(?,?,?)", (ms(2026, 12, 1, 16), "ACTIVE", ""))
        c.execute("INSERT INTO transitions(utc_ms,state,reason) VALUES(?,?,?)", (ms(2026, 12, 1, 17), "LOCKED", ""))
        self.now = ms(2026, 12, 1, 18)
        self.a, self.b = usage.range_ms(date(2026, 12, 1), date(2026, 12, 1))

    def test_partition_exclusive_and_correct(self):
        segs = PC.partition(self.st, self.a, self.b, self.now)
        tot = PC.totals_of(segs)
        self.assertEqual(sum(tot.values()), self.now - self.a)                 # every ms exactly once
        self.assertEqual(tot["nodata"], 8 * H)                                  # before the first recorded boot
        self.assertEqual(tot["off"], 2 * H)                                     # 12:00-14:00
        self.assertEqual(tot["sleep"], H // 2)
        self.assertEqual(tot["locked"], H)
        self.assertEqual(tot["active"], 4 * H)                                  # 09-12 (boot 1) + 16-17 (boot 2)
        self.assertEqual(tot["on"], 2 * H + H // 2)                             # 08-09, 14-15, 15:30-16: no tracker data

    def test_events_have_boot_sleep_wake_lock(self):
        segs = PC.partition(self.st, self.a, self.b, self.now)
        kinds = [e.kind for e in PC.events_between(self.st, self.a, self.b, segs, self.now)]
        for k in ("boot", "shutdown", "sleep", "wake", "locked"):
            self.assertIn(k, kinds)


class Productivity(unittest.TestCase):
    def setUp(self):
        self.st = Store(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
        self.now = ms(2026, 12, 10, 20)

    def add(self, cat, start, mins):
        c = self.st.con
        c.execute("INSERT OR IGNORE INTO apps(id,name,desktop_id,category_id,icon) VALUES(?,?,?,?,?)", (cat, cat, cat, cat, cat))
        c.execute("INSERT INTO intervals(session_id,app_id,category_id,start_utc_ms,end_utc_ms,duration_ms) VALUES('s',?,?,?,?,?)",
                  (cat, cat, start, start + mins * 60000, mins * 60000))

    def test_score_formula_and_config(self):
        d = ms(2026, 12, 8, 9)
        self.add("dev", d, 60); self.add("browser", d + 2 * H, 30); self.add("games", d + 4 * H, 10)
        v = PM.build(self.st, "day", date(2026, 12, 8), self.now)
        self.assertEqual(v.score, round(100 * (60 + 15) / 100))
        self.st.set("prod_classes", {"games": "productive"})                  # configurable classes
        v = PM.build(self.st, "day", date(2026, 12, 8), self.now)
        self.assertEqual(v.score, round(100 * (70 + 15) / 100))

    def test_no_data_is_none_not_zero(self):
        self.assertIsNone(PM.build(self.st, "day", date(2026, 12, 8), self.now).score)

    def test_goals_best_hours_and_compare(self):
        for day, mins in ((1, 300), (2, 120)):                                   # prev week: Dec 1-2 (Tue/Wed)
            self.add("dev", ms(2026, 12, day, 10), mins)
        self.add("dev", ms(2026, 12, 8, 10), 250); self.add("games", ms(2026, 12, 8, 15), 150)
        v = PM.build(self.st, "week", date(2026, 12, 8), self.now)
        self.assertEqual(v.goals["productive_met"], 1)                           # 250 >= 240
        self.assertEqual(v.goals["distracting_ok"], 0)                           # 150 > 120
        self.assertEqual(v.best_hours[0][0], 10)
        self.assertEqual(v.compare["label"], "last week")
        self.assertIsNotNone(v.compare["productive"])
        self.assertIn("not finished", v.compare["note"])

    def test_weekly_report_once_catchup_and_revision(self):
        self.add("dev", ms(2026, 12, 1, 10), 60); self.add("dev", ms(2026, 11, 24, 10), 60)
        out = tempfile.mkdtemp()
        made = PR.ensure_reports(self.st, out, today=date(2026, 12, 10), now_ms=self.now)
        self.assertEqual(len(made), 2)                                           # catch-up: two complete weeks
        self.assertEqual(PR.ensure_reports(self.st, out, today=date(2026, 12, 10), now_ms=self.now), [])
        p = PR.generate(self.st, date(2026, 11, 30), out, self.now, manual=True)
        self.assertTrue(p["file"].endswith("-r2.html"))


if __name__ == "__main__":
    unittest.main()
