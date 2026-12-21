import os, sys, tempfile, unittest
from datetime import date, datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from activity_monitor import model
from activity_monitor.engine import identity
from activity_monitor.store import Store

MIN = 60_000


def ms(d, h, m=0):
    return int(datetime(d.year, d.month, d.day, h, m).astimezone().timestamp() * 1000)


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(os.path.join(tempfile.mkdtemp(), "m.sqlite3"))
        for app, cat in (("brave", "browser"), ("kate", "dev")):
            self.s.upsert_app(identity.Identity(app, app.title(), app, ""), cat)
        self.day = date(2026, 6, 10)
        self.now = ms(date(2026, 6, 11), 12)

    def add(self, app, cat, h, m, dur_min, domain=None):
        self.s.insert_interval("t", app, domain, cat, ms(self.day, h, m), ms(self.day, h, m) + dur_min * MIN)

    def test_sort_and_tiebreak_and_share(self):
        self.add("kate", "dev", 8, 0, 30); self.add("brave", "browser", 9, 0, 30); self.add("kate", "dev", 10, 0, 30)
        v = model.build(self.s, "day", self.day, now_ms=self.now)
        self.assertEqual([r.name for r in v.rows], ["Kate", "Brave"])
        self.assertAlmostEqual(v.rows[0].share, 2 / 3)
        self.assertEqual(sum(c.ms for c in v.categories), v.total)    # stacked categories == total

    def test_upsert_keeps_good_name_over_raw_id(self):
        self.s.upsert_app(identity.Identity("g", "My Game", "g", ""), "games")
        self.s.upsert_app(identity.Identity("g", "g", "g", ""), "games")
        self.assertEqual(self.s.apps()["g"]["name"], "My Game")

    def test_empty_total_share_is_none(self):
        v = model.build(self.s, "day", self.day, now_ms=self.now)
        self.assertFalse(v.has_data)

    def test_hourly_bars_future_empty_and_week_context(self):
        self.add("kate", "dev", 8, 30, 20)
        v = model.build(self.s, "day", self.day, now_ms=ms(self.day, 12))
        self.assertEqual(len(v.hour_bars), 24)
        self.assertEqual(v.hour_bars[8].ms // MIN, 20)
        self.assertTrue(all(b.future for b in v.hour_bars[13:]))
        self.assertEqual(len(v.ctx_bars), 7)

    def test_daily_average_uses_elapsed_days(self):
        self.add("kate", "dev", 8, 0, 60)
        v = model.build(self.s, "week", self.day, now_ms=ms(date(2026, 6, 12), 12))  # Mon..Fri elapsed
        self.assertEqual(v.avg_days, 3)   # tracking began Wed 10th -> Wed,Thu,Fri
        self.assertEqual(v.daily_avg, 20 * MIN)

    def test_filter_by_selected_day_and_app(self):
        self.add("kate", "dev", 8, 0, 30); self.add("brave", "browser", 9, 0, 30)
        v = model.build(self.s, "week", self.day, selected_day=self.day, now_ms=self.now)
        self.assertEqual(v.total // MIN, 60)
        v = model.build(self.s, "week", self.day, app_filter="kate", now_ms=self.now)
        self.assertEqual([r.name for r in v.rows], ["Kate"])

    def test_timeline_merges_adjacent(self):
        self.add("kate", "dev", 8, 0, 10); self.add("kate", "dev", 8, 10, 10); self.add("brave", "browser", 8, 20, 5)
        segs = model.timeline(self.s, self.day, now_ms=self.now)
        self.assertEqual([(g.name, g.ms // MIN) for g in segs], [("Kate", 20), ("Brave", 5)])


class GapNoteTests(unittest.TestCase):
    def test_powered_off_time_is_not_reported_as_tracking_unavailable(self):
        st = Store(os.path.join(tempfile.mkdtemp(), "g.sqlite3"))
        day = date(2026, 12, 21)
        st.con.execute("INSERT INTO pc_boots VALUES('b1',?,NULL,'running')", (ms(day, 12, 56),))
        st.add_gap(ms(day, 0), ms(day, 12, 56), "collector-down")             # PC was off: no boot covers it
        v = model.build(st, "day", day, now_ms=ms(day, 20))
        self.assertEqual(v.coverage_note, "")
        st.add_gap(ms(day, 14), ms(day, 15), "collector-down")                # PC on, collector really down
        v = model.build(st, "day", day, now_ms=ms(day, 20))
        self.assertIn("1h 00m", v.coverage_note)

    def test_without_power_history_every_gap_counts(self):
        st = Store(os.path.join(tempfile.mkdtemp(), "g.sqlite3"))
        day = date(2026, 12, 21)
        st.add_gap(ms(day, 1), ms(day, 3), "collector-down")
        self.assertIn("2h 00m", model.build(st, "day", day, now_ms=ms(day, 20)).coverage_note)


if __name__ == "__main__":
    unittest.main()
