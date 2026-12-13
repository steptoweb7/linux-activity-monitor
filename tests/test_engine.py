"""Spec §10 test matrix with a fake clock and synthetic events."""
import os, sys, tempfile, time, unittest
from datetime import date, datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from activity_monitor import engine as E
from activity_monitor import usage
from activity_monitor.categories import Categories
from activity_monitor.store import Store

MIN = 60_000
T0 = 1_800_000_000_000  # fixed UTC start


class FakeClock:
    def __init__(self):
        self.m, self.u = 1_000_000, T0

    def mono_ms(self): return self.m
    def utc_ms(self): return self.u
    def advance(self, ms): self.m += ms; self.u += ms
    def jump_wall(self, ms): self.u += ms


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.store = Store(os.path.join(self.dir, "a.sqlite3"))
        self.clock = FakeClock()
        self.eng = E.Engine(self.store, Categories(os.path.join(self.dir, "none.json")), self.clock, "sess", "boot1")
        self.eng.start()
        self.eng.set_kwin_connected(True)
        self.eng.set_idle_available(True)

    def focus(self, app, **kw):
        self.eng.focus_changed("", app, **kw)

    def run_for(self, ms, step=5000):
        while ms > 0:
            d = min(step, ms)
            self.clock.advance(d)
            self.eng.tick()
            ms -= d

    def totals(self, app_filter=None):
        self.eng.shutdown()
        t = usage.aggregate(self.store.intervals_between(0, T0 * 2), 0, T0 * 2, app_filter)
        return {k: v // MIN for k, v in t.per_app.items()}, t

    def no_overlap(self):
        rows = self.store.con.execute("SELECT start_utc_ms,end_utc_ms FROM intervals ORDER BY start_utc_ms").fetchall()
        for (s1, e1), (s2, e2) in zip(rows, rows[1:]):
            self.assertLessEqual(e1, s2)
        for s, e in rows:
            self.assertGreaterEqual(e, s)


class Measurement(Base):
    def test_T01_background_browser_gets_zero(self):
        self.focus("org.kde.kate"); self.run_for(10 * MIN)
        tot, _ = self.totals()
        self.assertEqual(tot, {"org.kde.kate": 10})

    def test_T02_switch_editor_to_browser(self):
        self.focus("org.kde.kate"); self.run_for(3 * MIN)
        self.focus("com.brave.Browser"); self.run_for(7 * MIN)
        tot, _ = self.totals()
        self.assertEqual(tot, {"org.kde.kate": 3, "com.brave.Browser": 7})
        self.assertEqual(sum(tot.values()), 10)


class Lifecycle(Base):
    def test_T09_idle_counts_only_threshold(self):
        self.focus("org.kde.kate"); self.run_for(5 * MIN)
        self.eng.idle_changed(True)               # threshold reached at last input + 5 min
        self.run_for(15 * MIN)
        tot, _ = self.totals()
        self.assertEqual(tot, {"org.kde.kate": 5})

    def test_T10_lock_excluded(self):
        self.focus("org.kde.kate"); self.run_for(2 * MIN)
        self.eng.lock_changed(True); self.run_for(10 * MIN)
        self.eng.lock_changed(False)
        self.assertEqual(self.eng.state, E.UNKNOWN)   # needs a fresh focus snapshot
        self.focus("org.kde.kate", snapshot=True); self.run_for(MIN)
        tot, _ = self.totals()
        self.assertEqual(tot, {"org.kde.kate": 3})

    def test_T11_suspend_counts_zero(self):
        self.focus("org.kde.kate"); self.run_for(MIN)
        self.eng.suspend_changed(True); self.clock.advance(60 * MIN)
        self.eng.suspend_changed(False)
        self.focus("org.kde.kate", snapshot=True); self.run_for(MIN)
        tot, _ = self.totals()
        self.assertEqual(tot, {"org.kde.kate": 2})

    def test_T12_crash_recovers_to_last_checkpoint_only(self):
        self.focus("org.kde.kate")
        self.run_for(20_000, 10_000)              # checkpoints at 10 s and 20 s
        self.clock.advance(5_000)                 # crash at 25 s: no clean shutdown
        store2 = Store(self.store.path)
        eng2 = E.Engine(store2, self.eng.cats, self.clock, "sess", "boot1")
        self.clock.advance(3600_000)              # collector was down for an hour
        eng2.start()
        row = store2.con.execute("SELECT duration_ms,source FROM intervals").fetchall()
        self.assertEqual(row, [(20_000, "recovered")])
        self.assertTrue(store2.gaps_between(0, T0 * 2))   # downtime recorded, not counted

    def test_T13_midnight_split(self):
        s = int(datetime(2026, 6, 10, 23, 55).astimezone().timestamp() * 1000)
        self.store.upsert_app(E.identity.Identity("a", "A", "a", ""), "other")
        self.store.insert_interval("x", "a", None, "other", s, s + 10 * MIN)
        first, last = date(2026, 6, 10), date(2026, 6, 11)
        a, b = usage.range_ms(first, last)
        t = usage.aggregate(self.store.intervals_between(a, b), a, b)
        self.assertEqual((t.day_total(first) // MIN, t.day_total(last) // MIN), (5, 5))

    def test_T15_duplicate_and_out_of_order_events(self):
        self.focus("org.kde.kate", seq=5); self.run_for(MIN)
        self.focus("com.brave.Browser", seq=4)            # stale: ignored
        self.focus("org.kde.kate", seq=5)                 # duplicate: ignored, no split
        self.run_for(MIN)
        self.focus("org.kde.kate", seq=6); self.run_for(MIN)   # same focus again: no split
        tot, _ = self.totals()
        self.assertEqual(tot, {"org.kde.kate": 3})
        self.assertEqual(self.store.con.execute("SELECT COUNT(*) FROM intervals").fetchone()[0], 1)
        self.no_overlap()

    def test_T16_pause_and_excluded_app(self):
        self.focus("org.kde.kate"); self.eng.pause_changed(True); self.run_for(5 * MIN)
        self.eng.pause_changed(False); self.eng.set_exclusions(["org.kde.kate"]); self.run_for(5 * MIN)
        tot, _ = self.totals()
        self.assertEqual(tot, {})

    def test_T17_missing_kwin_sensor_is_unknown(self):
        self.focus("org.kde.kate"); self.run_for(MIN)
        self.eng.set_kwin_connected(False); self.run_for(10 * MIN)
        self.assertEqual(self.eng.state, E.UNKNOWN)
        tot, _ = self.totals()
        self.assertEqual(tot, {"org.kde.kate": 1})

    def test_T19_reboot_does_not_bridge(self):
        self.focus("org.kde.kate"); self.run_for(20_000, 10_000)
        store2 = Store(self.store.path)
        eng2 = E.Engine(store2, self.eng.cats, self.clock, "sess", "boot2")
        self.clock.advance(1000 * MIN)
        eng2.start()
        self.assertEqual(store2.con.execute("SELECT SUM(duration_ms) FROM intervals").fetchone()[0], 20_000)

    def test_T20_csv_matches_raw_totals(self):
        self.focus("org.kde.kate"); self.run_for(3 * MIN); self.focus("com.brave.Browser"); self.run_for(2 * MIN)
        tot, t = self.totals()
        path = self.store.export_csv(os.path.join(self.dir, "x.csv"))
        import csv
        rows = list(csv.DictReader(open(path)))
        self.assertEqual(sum(int(r["duration_ms"]) for r in rows), t.total)

    def test_clock_jump_uses_monotonic_duration(self):
        self.focus("org.kde.kate"); self.run_for(MIN)
        self.clock.jump_wall(2 * 3600_000); self.run_for(MIN)   # wall clock leaps +2 h
        tot, t = self.totals()
        self.assertLessEqual(t.total, 2 * MIN + 10_000)
        self.no_overlap()


class Dst(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("TZ"); os.environ["TZ"] = "Europe/Berlin"; time.tzset()

    def tearDown(self):
        if self.old is None: os.environ.pop("TZ", None)
        else: os.environ["TZ"] = self.old
        time.tzset()

    def test_T14_dst_day_lengths_and_repeated_hour(self):
        spring = usage.range_ms(date(2026, 3, 29), date(2026, 3, 29))
        fall = usage.range_ms(date(2026, 10, 25), date(2026, 10, 25))
        self.assertEqual((spring[1] - spring[0]) // usage.HOUR_MS, 23)
        self.assertEqual((fall[1] - fall[0]) // usage.HOUR_MS, 25)
        pieces = list(usage.hour_pieces(*fall))
        keys = [(h, off) for _, h, off, _ in pieces]
        self.assertEqual(len(pieces), 25)
        self.assertEqual(len(set(keys)), 25)         # the repeated 03:00 hour keeps its offset


if __name__ == "__main__":
    unittest.main()
