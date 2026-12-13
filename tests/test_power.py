"""Power recording acceptance tests (fake provider + fake clock)."""
import os, sys, tempfile, time, unittest
from datetime import datetime
from decimal import Decimal
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from activity_monitor import power as P
from activity_monitor.store import Store

H = 3_600_000
T0 = int(datetime(2026, 6, 10, 8, 0).astimezone().timestamp() * 1000)


class Clock:
    def __init__(self, utc=T0): self.m, self.u = 5_000_000, utc
    def mono_ms(self): return self.m
    def utc_ms(self): return self.u
    def advance(self, ms): self.m += ms; self.u += ms
    def jump_wall(self, ms): self.u += ms


class Base(unittest.TestCase):
    def setUp(self):
        self.store = Store(os.path.join(tempfile.mkdtemp(), "p.sqlite3"))
        self.clock = Clock()
        self.prov = P.FakeProvider(ac=True)
        self.rec = P.PowerRecorder(self.store, self.prov, self.clock, "boot", 5)

    def run_for(self, ms, step=5000):
        self.rec.sample()
        while ms > 0:
            d = min(step, ms); self.clock.advance(d); self.rec.sample(); ms -= d

    def totals(self):
        self.rec.shutdown()
        wh, cost, covered = self.store.con.execute(
            "SELECT COALESCE(SUM(energy_wh),0), SUM(cost), COALESCE(SUM(covered_s),0) FROM power_buckets").fetchone()
        return wh, cost, covered

    def add_tariff(self, frm, price, to=None, confirmed=1):
        self.store.con.execute("INSERT INTO power_tariffs(valid_from_ms,valid_to_ms,price_per_kwh,confirmed,source) "
                               "VALUES(?,?,?,?,?)", (frm, to, str(price), confirmed, "test"))
        self.rec.reload_tariffs()


class Acceptance(Base):
    def test_constant_100w_10h_is_1kwh_and_1_65_cost(self):
        self.add_tariff(0, "1.65"); self.prov.value = 100.0
        self.run_for(10 * H)
        wh, cost, _ = self.totals()
        self.assertAlmostEqual(wh, 1000, places=3)
        self.assertEqual(P.money(Decimal(str(cost))), Decimal("1.65"))

    def test_canonical_source_is_the_plug_not_the_sum(self):
        plug = P.FakeProvider(ac=True, device_key="plug"); plug.value = 200
        psu = P.FakeProvider(ac=False, device_key="psu"); psu.value = 180
        gpu = P.FakeProvider(ac=False, device_key="gpu"); gpu.value = 100
        prov = P.choose([plug, psu, gpu])
        self.assertIs(prov, plug)
        rec = P.PowerRecorder(self.store, prov, self.clock, "b", 5)
        for _ in range(721):                       # 1 hour of 5 s samples
            rec.sample(); self.clock.advance(5000)
        rec.shutdown()
        wh = self.store.con.execute("SELECT SUM(energy_wh) FROM power_buckets").fetchone()[0]
        self.assertAlmostEqual(wh, 200, delta=1.5)   # 200 W, not 480 W

    def test_psu_180w_at_90pct_is_estimated_200w(self):
        psu = P.FakeProvider(ac=False, device_key="psu"); psu.value = 180
        rec = P.PowerRecorder(self.store, psu, self.clock, "b", 5, curve=lambda w: (0.9, True))
        for _ in range(721):
            rec.sample(); self.clock.advance(5000)
        rec.shutdown()
        wh, q = self.store.con.execute("SELECT SUM(energy_wh), MAX(quality) FROM power_buckets").fetchone()
        self.assertAlmostEqual(wh, 200, delta=1.5)
        self.assertEqual(q, "estimated_ac")            # visibly labelled estimated
        self.assertEqual(P.QUALITY_LABEL[q], "Estimated AC")

    def test_tariff_change_after_first_kwh(self):
        self.add_tariff(0, "1.50", to=T0 + 5 * H); self.add_tariff(T0 + 5 * H, "1.70")
        self.prov.value = 200                          # 200 W: 1 kWh per 5 h
        self.run_for(10 * H)
        wh, cost, _ = self.totals()
        self.assertAlmostEqual(wh, 2000, places=2)
        self.assertEqual(P.money(Decimal(str(cost))), Decimal("3.20"))

    def test_suspend_two_hours_is_gap_not_zero_or_extrapolated(self):
        self.prov.value = 100; self.run_for(10 * 60_000)
        self.rec.suspend(True); self.prov.value = None
        self.clock.u += 2 * H                          # monotonic clock does not advance in suspend
        self.rec.suspend(False); self.prov.value = 100
        self.run_for(10 * 60_000)
        wh, _, covered = self.totals()
        self.assertAlmostEqual(covered, 20 * 60, delta=10)
        self.assertAlmostEqual(wh, 100 * 20 / 60, delta=0.5)   # only the 20 covered minutes
        gaps = self.store.con.execute("SELECT reason, end_utc_ms-start_utc_ms FROM power_gaps").fetchall()
        self.assertEqual(gaps[0][0], "sleep"); self.assertGreaterEqual(gaps[0][1], 2 * H)

    def test_missing_tariff_energy_visible_cost_unavailable(self):
        self.prov.value = 100; self.run_for(H)
        wh, cost, _ = self.totals()
        self.assertGreater(wh, 90); self.assertIsNone(cost)

    def test_unplug_is_gap_and_permission_loss_never_zero(self):
        self.prov.value = 100; self.run_for(60_000)
        self.prov.value = None; self.run_for(5 * 60_000)
        self.prov.value = 100; self.run_for(60_000)
        wh, _, covered = self.totals()
        self.assertAlmostEqual(covered, 120, delta=10)
        self.assertEqual(self.store.con.execute("SELECT reason FROM power_gaps").fetchone()[0], "sensor-unavailable")

    def test_rejects_implausible_values(self):
        for bad in (-5.0, float("nan"), float("inf"), 99999.0):
            self.prov.value = bad; self.assertIsNone(self.rec.sample())
        self.prov.value = 0.0                           # a legitimate zero is valid
        self.assertIsNotNone(self.rec.sample())

    def test_clock_jump_no_negative_or_duplicate_energy(self):
        self.prov.value = 100; self.run_for(60_000)
        self.clock.jump_wall(-3 * H); self.run_for(60_000)
        wh, _, covered = self.totals()
        self.assertGreater(wh, 0); self.assertLessEqual(covered, 125)
        self.assertEqual(self.store.con.execute("SELECT COUNT(*) FROM power_gaps WHERE reason='clock-jump'").fetchone()[0], 1)

    def test_midnight_split_and_hour_buckets(self):
        c = Clock(int(datetime(2026, 6, 10, 23, 55).astimezone().timestamp() * 1000))
        rec = P.PowerRecorder(self.store, self.prov, c, "b", 5)
        self.prov.value = 120
        rec.sample()
        for _ in range(120): c.advance(5000); rec.sample()    # 10 minutes across midnight
        rec.shutdown()
        rows = self.store.con.execute("SELECT start_utc_ms,energy_wh FROM power_buckets ORDER BY start_utc_ms").fetchall()
        self.assertEqual(len(rows), 2)
        self.assertAlmostEqual(rows[0][1], 10, delta=0.2); self.assertAlmostEqual(rows[1][1], 10, delta=0.2)

    def test_segments_coalesce_to_about_a_minute_despite_wall_jitter(self):
        self.prov.value = 100
        self.rec.sample()
        for i in range(120):                            # 10 minutes; wall clock drifts +-3 ms per tick
            self.clock.advance(5000); self.clock.u += (3 if i % 2 else -3); self.rec.sample()
        self.rec.shutdown()
        n = self.store.con.execute("SELECT COUNT(*) FROM power_segments").fetchone()[0]
        self.assertLessEqual(n, 12)
        wh = self.store.con.execute("SELECT SUM(energy_wh) FROM power_buckets").fetchone()[0]
        self.assertAlmostEqual(wh, 100 * 600 / 3600, places=2)

    def test_duplicate_segment_not_counted_twice(self):
        self.prov.value = 100; self.run_for(5 * 60_000); self.rec.shutdown()
        before = self.store.con.execute("SELECT SUM(energy_wh) FROM power_buckets").fetchone()[0]
        seg = self.store.con.execute("SELECT source_id,start_utc_ms,end_utc_ms,energy_wh,method,quality,curve_version,"
                                     "covered_s,peak_w FROM power_segments LIMIT 1").fetchone()
        cur = self.store.con.execute("INSERT OR IGNORE INTO power_segments(source_id,start_utc_ms,end_utc_ms,energy_wh,"
                                     "method,quality,curve_version,covered_s,peak_w) VALUES(?,?,?,?,?,?,?,?,?)", seg)
        self.assertEqual(cur.rowcount, 0)
        self.assertEqual(self.store.con.execute("SELECT SUM(energy_wh) FROM power_buckets").fetchone()[0], before)

    def test_recalc_is_explicit_only(self):
        self.prov.value = 100; self.add_tariff(0, "1.00"); self.run_for(H); self.rec.shutdown()
        c0 = self.store.con.execute("SELECT SUM(cost) FROM power_buckets").fetchone()[0]
        self.store.con.execute("UPDATE power_tariffs SET price_per_kwh='2.00'"); self.rec.reload_tariffs()
        self.assertEqual(self.store.con.execute("SELECT SUM(cost) FROM power_buckets").fetchone()[0], c0)
        self.rec.recalc_costs()
        self.assertAlmostEqual(self.store.con.execute("SELECT SUM(cost) FROM power_buckets").fetchone()[0], c0 * 2, places=6)


class Units(unittest.TestCase):
    def test_efficiency_interpolation_and_low_confidence(self):
        self.assertAlmostEqual(P.efficiency(500)[0], 0.9282); self.assertTrue(P.efficiency(500)[1])
        self.assertAlmostEqual(P.efficiency(150)[0], (0.8890 + 0.9221) / 2); self.assertFalse(P.efficiency(50)[1])
        self.assertFalse(P.efficiency(1200)[1])

    def test_tariff_overlap_rejected_and_decimal_cost(self):
        ex = [{"valid_from_ms": 0, "valid_to_ms": 100, "price_per_kwh": "1.65", "confirmed": 1}]
        self.assertIsNotNone(P.validate_new_tariff(ex, {"valid_from_ms": 50, "valid_to_ms": 200, "price_per_kwh": "1"}))
        self.assertIsNone(P.validate_new_tariff(ex, {"valid_from_ms": 100, "valid_to_ms": None, "price_per_kwh": "1"}))
        self.assertEqual(P.money(P.cost_for(ex, 0, 100, 2400)), Decimal("3.96"))    # 2.4 kWh x 1.65

    def test_psu_discovery_by_name_and_label(self):
        root = tempfile.mkdtemp()
        for i, (name, label) in enumerate((("amdgpu", "ppt"), ("corsairpsu", "power total"))):
            d = os.path.join(root, f"hwmon{i + 3}"); os.makedirs(d)
            open(os.path.join(d, "name"), "w").write(name + "\n")
            open(os.path.join(d, "power1_label"), "w").write(label + "\n")
            open(os.path.join(d, "power1_input"), "w").write("184000000\n")
        found, notes = P.discover_psu(root)
        self.assertEqual(len(found), 1); self.assertEqual(found[0].read().watts, 184.0)

    def test_dst_hour_start(self):
        old = os.environ.get("TZ"); os.environ["TZ"] = "Europe/Berlin"; time.tzset()
        try:
            t = int(datetime(2026, 10, 25, 3, 30).astimezone().timestamp() * 1000)   # repeated hour
            self.assertEqual(P.hour_start_ms(t) % H, 0)
            self.assertEqual(P.hour_start_ms(t + H) - P.hour_start_ms(t), H)
        finally:
            if old is None: os.environ.pop("TZ", None)
            else: os.environ["TZ"] = old
            time.tzset()


if __name__ == "__main__":
    unittest.main()


class ModelAndReports(Base):
    def fill(self, hours=6, watts=100.0):
        self.prov.value = watts; self.run_for(hours * H); self.rec.shutdown()

    def test_model_totals_and_avg_w(self):
        from activity_monitor import power_model as M
        from datetime import date
        self.add_tariff(0, "1.65"); self.fill(5, 100.0)
        v = M.build(self.store, "day", date(2026, 6, 10), now_ms=T0 + 12 * H)
        self.assertAlmostEqual(v.energy_wh, 500, places=2)
        self.assertEqual(P.money(v.cost), Decimal("0.83"))
        self.assertAlmostEqual(v.avg_w, 100, places=2)
        self.assertEqual(len(v.bars), 24)
        self.assertTrue(v.bars[3].nodata)            # hour 03:00 has no data: hatch/gap, not a zero bar
        self.assertTrue(all(b.future for b in v.bars[20:]))

    def test_no_data_means_no_energy_and_unavailable_compare(self):
        from activity_monitor import power_model as M
        from datetime import date
        v = M.build(self.store, "week", date(2026, 6, 10), now_ms=T0)
        self.assertFalse(v.has_data); self.assertIsNone(v.cost); self.assertIsNone(v.avg_w)

    def test_weekly_report_once_and_catch_up(self):
        from activity_monitor import power_report as R
        from datetime import date
        self.fill(8, 150.0)                           # Wed 10 Jun 2026
        d = tempfile.mkdtemp()
        out = R.ensure_reports(self.store, d, today=date(2026, 6, 15), now_ms=T0 + 6 * 24 * H)   # Monday after
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["period_start"], "2026-06-08")
        self.assertIsNone(out[0]["cost"])          # no tariff: cost unavailable, energy visible
        self.assertGreater(out[0]["energy_kwh"], 1.0)
        again = R.ensure_reports(self.store, d, today=date(2026, 6, 15), now_ms=T0 + 7 * 24 * H)
        self.assertEqual(again, [])                    # unique period key: no duplicate
        self.assertEqual(self.store.con.execute("SELECT COUNT(*) FROM power_reports").fetchone()[0], 1)
        man = R.generate(self.store, date(2026, 6, 8), d, manual=True)
        self.assertEqual(self.store.con.execute("SELECT MAX(revision) FROM power_reports").fetchone()[0], 2)
        self.assertTrue(os.path.exists(man["file"]))

    def test_comparison_unavailable_when_previous_empty_and_partial_labelled(self):
        from activity_monitor import power_model as M
        from datetime import date
        self.fill(4, 100.0)
        v = M.build(self.store, "week", date(2026, 6, 10), now_ms=T0 + 10 * H)
        self.assertTrue("Unavailable" in v.compare["note"])
