import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from activity_monitor import power as P, power_attr as A
from activity_monitor.store import Store


class Cgroup(unittest.TestCase):
    def test_grouping_ids(self):
        f = lambda p: A.app_from_cgroup("0::/user.slice/user-1000.slice/user@1000.service/app.slice/" + p)
        self.assertEqual(f("app-flatpak-com.brave.Browser-1541558390.scope"), "com.brave.Browser")
        self.assertEqual(f("app-steam-app3572239627-102945.scope"), "steam_app_3572239627")
        self.assertEqual(f("app-org.kde.konsole@4f2a1c.service"), "org.kde.konsole")
        self.assertEqual(f("app-gnome-firefox-9911.scope"), "firefox")
        self.assertIsNone(A.app_from_cgroup("0::/user.slice/user-1000.slice/user@1000.service/session.slice/plasma-kwin_wayland.service"))
        self.assertIsNone(A.app_from_cgroup("0::/system.slice/sshd.service"))


class Split(unittest.TestCase):
    def test_cpu_gpu_split_and_unattributed(self):
        # PSU 200 W DC -> 220 W AC (ratio 1.1); CPU 60 W, apps use 50% / 25% of all cpu time; GPU 100 W, app A busy 40%
        out, un, scaled = A.split_energy(200, 220, 60, {"a": 0.5, "b": 0.25}, [(100, {"a": 0.4})])
        self.assertFalse(scaled)
        self.assertAlmostEqual(out["a"][0], 60 * 0.5 * 1.1)
        self.assertAlmostEqual(out["b"][0], 60 * 0.25 * 1.1)
        self.assertAlmostEqual(out["a"][1], 100 * 0.4 * 1.1)
        self.assertAlmostEqual(sum(c + g for c, g in out.values()) + un, 220)

    def test_never_exceeds_total_no_double_counting(self):
        out, un, scaled = A.split_energy(100, 100, 90, {"a": 1.0}, [(80, {"b": 1.0})])
        self.assertTrue(scaled)
        self.assertAlmostEqual(sum(c + g for c, g in out.values()), 100)
        self.assertAlmostEqual(un, 0)

    def test_no_sensors_everything_unattributed(self):
        out, un, _ = A.split_energy(150, 165, None, {}, [])
        self.assertEqual(out, {}); self.assertAlmostEqual(un, 165)


class Acc(unittest.TestCase):
    def setUp(self):
        self.store = Store(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))

    def test_hour_split_and_additive_flush(self):
        acc = A.Accumulator(self.store, flush_s=10 ** 9)
        h = 3_600_000 * 1000
        acc.add(h + 1_800_000 + 5000, 10, {"a": (36.0, 0.0)}, 4.0, P.hour_start_ms)   # crosses nothing
        acc.add(h + 3_600_000 + 5000, 10, {"a": (36.0, 0.0)}, 0.0, P.hour_start_ms)   # 5 s before + 5 s after the hour
        acc.flush(); acc.flush()
        rows = dict(((s, a), wh) for s, a, wh in self.store.con.execute("SELECT start_utc_ms,app_id,wh FROM power_apps"))
        self.assertAlmostEqual(rows[(h, "a")], 36 * 15 / 3600)
        self.assertAlmostEqual(rows[(h + 3_600_000, "a")], 36 * 5 / 3600)
        self.assertAlmostEqual(rows[(h, A.UNATTRIBUTED)], 4 * 10 / 3600)


class FakeProc(unittest.TestCase):
    def test_telemetry_reads_cpu_gpu_and_groups_processes(self):
        root = tempfile.mkdtemp()
        proc, hw, rapl = (os.path.join(root, x) for x in ("proc", "hwmon", "rapl"))
        os.makedirs(rapl); os.makedirs(proc)
        open(os.path.join(rapl, "max_energy_range_uj"), "w").write("1000000000")
        def write_rapl(v): open(os.path.join(rapl, "energy_uj"), "w").write(str(v))
        def mk(pid, cg, utime, fd=None):
            d = os.path.join(proc, str(pid)); os.makedirs(os.path.join(d, "fdinfo"), exist_ok=True)
            open(os.path.join(d, "cgroup"), "w").write("0::/user.slice/user@1000.service/app.slice/" + cg + "\n")
            fields = ["S"] + ["0"] * 10 + [str(utime), "0"] + ["0"] * 6 + ["100"] + ["0"] * 10   # [11]=utime [12]=stime [19]=start
            open(os.path.join(d, "stat"), "w").write(f"{pid} (x y) " + " ".join(fields))
            if fd is not None:
                open(os.path.join(d, "fdinfo", "5"), "w").write(f"drm-driver:\tamdgpu\ndrm-client-id:\t7\ndrm-pdev:\t0000:03:00.0\ndrm-engine-gfx:\t{fd} ns\n")
        def cpu(busy, total): open(os.path.join(proc, "stat"), "w").write(f"cpu {busy} 0 0 {total - busy} 0 0 0 0\n")
        os.makedirs(os.path.join(hw, "hwmon3")); os.symlink(root, os.path.join(hw, "hwmon3", "device"))
        open(os.path.join(hw, "hwmon3", "name"), "w").write("amdgpu\n")
        open(os.path.join(hw, "hwmon3", "power1_average"), "w").write("100000000\n")
        write_rapl(0)
        t = A.Telemetry(proc, rapl, hw, uid=os.stat(proc).st_uid)
        t.gpu_power = {"0000:03:00.0": os.path.join(hw, "hwmon3", "power1_average")}
        write_rapl(0); cpu(0, 1000); mk(1, "app-x-1.scope", 0, 0); mk(2, "app-x-1.scope", 0)
        self.assertIsNone(t.tick(0.0))
        write_rapl(60_000_000); cpu(250, 2000); mk(1, "app-x-1.scope", 100, 500_000_000); mk(2, "app-x-1.scope", 150)
        out = t.tick(10.0)
        self.assertAlmostEqual(out["cpu_w"], 6.0)
        self.assertAlmostEqual(out["cpu_shares"]["x"], 250 / 1000)          # two processes of one app counted once, grouped
        self.assertAlmostEqual(out["gpus"][0][1]["x"], 0.05)


if __name__ == "__main__":
    unittest.main()


class TopApps(unittest.TestCase):
    def test_shares_sum_to_100_and_costs_follow_tariff(self):
        from activity_monitor import power_model as M
        st = Store(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
        st.con.execute("INSERT INTO power_tariffs(valid_from_ms,price_per_kwh,vat_included,confirmed,source) VALUES(0,'2',1,1,'x')")
        h = 3_600_000 * 400
        for a, wh in (("a", 500), ("b", 300), ("c", 10), ("d", 8), ("e", 6), ("f", 4), ("g", 2), (A.UNATTRIBUTED, 170)):
            st.con.execute("INSERT INTO power_apps VALUES(?,?,?,?,?)", (h, a, wh, wh, 0))
        t = M.top_apps(st, h, h + 3_600_000, {"a": {"name": "Alpha", "icon": "x"}})
        self.assertEqual([r.name for r in t.rows][:2], ["Alpha", "b"])
        self.assertEqual(len(t.rows), 5)
        self.assertEqual(t.other.name, "2 other apps")
        self.assertAlmostEqual(sum(r.share for r in t.rows) + t.other.share + t.unattributed.share, 1.0)
        self.assertEqual(str(P.money(t.rows[0].cost)), "1.00")       # 0.5 kWh x 2 per kWh


class IntegratedGpuTests(unittest.TestCase):
    def test_apu_socket_power_is_not_counted_twice(self):
        root = tempfile.mkdtemp()
        hw, rapl = os.path.join(root, "hwmon"), os.path.join(root, "rapl")
        os.makedirs(rapl); open(os.path.join(rapl, "energy_uj"), "w").write("1000\n")
        for n, f in (("hwmon3", "power1_average"), ("hwmon4", "power1_input")):
            d = os.path.join(hw, n); os.makedirs(d)
            open(os.path.join(d, "name"), "w").write("amdgpu\n")
            open(os.path.join(d, f), "w").write("30000000\n")
            os.makedirs(os.path.join(d, "dev_" + n))
            os.symlink(os.path.join(d, "dev_" + n), os.path.join(d, "device"))
        t = A.Telemetry(proc=os.path.join(root, "proc"), rapl=rapl, hwmon=hw)
        self.assertEqual(sorted(os.path.basename(os.path.dirname(p)) for p in t.gpu_power.values()), ["hwmon3"])
        self.assertTrue(any("not counted a second time" in n for n in t.notes))


class AppPowerCardTests(unittest.TestCase):
    def test_app_detail_card_shows_energy_and_na(self):
        import os, tempfile
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from activity_monitor import power_page
        app = QApplication.instance() or QApplication([])
        s = Store(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
        s.con.execute("INSERT INTO power_tariffs(valid_from_ms,price_per_kwh,vat_included,confirmed,source) VALUES(0,'2',1,1,'t')")
        s.con.execute("INSERT INTO power_apps VALUES(0,'org.example.Game',500,200,300)")
        s.con.execute("INSERT INTO power_apps VALUES(0,'org.example.Other',500,500,0)")
        card = power_page.AppPowerCard()
        card.show_app(s, "org.example.Game", 0, 3_600_000, {}, None, "Day")
        self.assertEqual(card.m_energy.value.text(), "0.50 kWh")
        self.assertEqual(card.m_share.value.text(), "50.0%")
        self.assertEqual(card.m_cost.value.text(), "1.00 USD")
        self.assertEqual(card.m_live.value.text(), "N/A")           # no live data -> N/A, not 0
        card.show_app(s, "org.example.Missing", 0, 3_600_000, {}, None, "Day")
        self.assertEqual(card.m_energy.value.text(), "N/A")
