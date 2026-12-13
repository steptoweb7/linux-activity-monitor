"""Renders the real dashboard widgets with SYNTHETIC demo data into PNG screenshots (light and dark).
The data is generated here and is never mixed into a real database.   usage: python tools/screenshots.py OUT_DIR"""
import os, random, sys, tempfile
from datetime import date, datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from activity_monitor.engine import identity
from activity_monitor.store import Store
from activity_monitor import dashboard, theme

MIN = 60_000


def seed(path):
    s = Store(path)
    s.set("currency", "EUR")
    apps = [("org.mozilla.firefox", "Firefox", "browser", "firefox"), ("org.example.Assistant", "Local Assistant", "ai", "applications-science"),
            ("org.kde.konsole", "Konsole", "dev", "utilities-terminal"), ("org.example.Game", "Example Game", "games", "applications-games"),
            ("org.kde.dolphin", "Dolphin", "other", "system-file-manager"), ("org.example.Chat", "Team Chat", "social", "internet-chat")]
    for a, n, c, i in apps:
        s.upsert_app(identity.Identity(a, n, a, i), c)
    random.seed(4)
    today = date.today()
    s.set("tracking_started_utc_ms", int((datetime.now() - timedelta(days=8)).timestamp() * 1000))
    for back in range(7, -1, -1):
        d = today - timedelta(days=back)
        for h in range(7, 23):
            if back == 0 and h > datetime.now().hour:
                break
            t = int(datetime(d.year, d.month, d.day, h).astimezone().timestamp() * 1000)
            off = 0
            for a, n, c, i in apps:
                dur = random.choice([0, 0, 4, 8, 15, 22]) * MIN
                if a == "org.mozilla.firefox" and dur:
                    for dom, share in (("example.org", .5), ("docs.example.org", .3)):
                        x = int(dur * share)
                        s.insert_interval("p", a, dom, c, t + off, t + off + x); off += x
                    rest = dur - int(dur * .8)
                    s.insert_interval("p", a, None, c, t + off, t + off + rest); off += rest
                elif dur and off + dur <= 60 * MIN:
                    s.insert_interval("p", a, None, c, t + off, t + off + dur); off += dur
    seed_power(s)
    seed_pc(s)
    return s


def seed_pc(s):
    """synthetic boots, sleeps and tracker states (demo)."""
    today = date.today()
    ms = lambda d, h, m=0: int(datetime(d.year, d.month, d.day, h, m).astimezone().timestamp() * 1000)
    for back in range(40, -1, -1):
        d = today - timedelta(days=back)
        end = ms(d, 23, 30) if back else None
        s.con.execute("INSERT OR REPLACE INTO pc_boots VALUES(?,?,?,?)", (f"b{back}", ms(d, 8, 40 + back % 20), end, "shutdown" if back else "running"))
        s.con.execute("INSERT OR REPLACE INTO pc_sleeps VALUES(?,?,?,?)", (f"b{back}", ms(d, 13), ms(d, 13, 25 + back % 30), "suspend"))
        for h0, h1, st in ((9, 12, "ACTIVE"), (12, 13, "IDLE"), (14, 17, "ACTIVE"), (17, 18, "LOCKED"), (18, 22, "ACTIVE")):
            s.con.execute("INSERT INTO transitions(utc_ms,state,reason) VALUES(?,?,?)", (ms(d, h0, 5), st, "x"))


def seed_power(s):
    """synthetic power data (demo)."""
    import math
    s.con.execute("INSERT OR IGNORE INTO power_sources(id,kind,device_key,scope,model) VALUES('psu_hwmon:x','psu_hwmon','x','pc_dc','Example PSU')")
    now = int(datetime.now().timestamp() * 1000)
    today = date.today()
    for back in range(40, -1, -1):
        d = today - timedelta(days=back)
        for h in range(24):
            hs = int(datetime(d.year, d.month, d.day, h).astimezone().timestamp() * 1000)
            if hs >= now or (back % 11 == 5 and h < 12):
                continue
            w = 120 + 90 * math.sin(h / 24 * 6.28) ** 2 + (140 if 18 <= h <= 22 else 0)
            s.con.execute("INSERT OR REPLACE INTO power_buckets VALUES(?,?,?,?,?,?,?)", (hs, hs + 3600000, w, 3600, w * 1.5, w / 1000 * 0.30, "estimated_ac"))
    names = [("org.example.Game", 0.34), ("org.mozilla.firefox", 0.14), ("org.example.Chat", 0.05), ("org.kde.konsole", 0.03),
             ("org.example.Assistant", 0.02), ("org.kde.dolphin", 0.01), ("__unattributed__", 0.41)]
    for (hs,) in s.con.execute("SELECT start_utc_ms FROM power_buckets").fetchall():
        wh = s.con.execute("SELECT energy_wh FROM power_buckets WHERE start_utc_ms=?", (hs,)).fetchone()[0]
        for app, f in names:
            s.con.execute("INSERT OR REPLACE INTO power_apps VALUES(?,?,?,?,?)", (hs, app, wh * f, wh * f * 0.6, wh * f * 0.4 if app != "__unattributed__" else 0))
    s.con.execute("INSERT INTO power_tariffs(valid_from_ms,price_per_kwh,vat_included,confirmed,source) VALUES(0,'0.30',1,1,'demo tariff')")
    s.con.execute("INSERT INTO power_samples(source_id,boot_id,utc_ms,mono_ns,watts) VALUES('psu_hwmon:x','b',?,1,190)", (now,))


class FakeClient:
    def call_str(self, name, *a):
        import json
        if name == "PowerDiagnostics":
            return json.dumps({"source": {"kind": "psu_hwmon", "model": "Example PSU", "scope": "pc_dc", "ac": False,
                                          "lines": ["Sensor file: /sys/class/hwmon/hwmonN/power1_input"]}, "notes": [], "last_error": None})
        if name == "PowerLiveApps":
            return json.dumps({"utc_ms": 0, "ac_w": 207, "unattributed_w": 82, "scaled": False, "cpu_telemetry": True, "apps": {
                "org.example.Game": {"w": 71, "cpu_w": 20, "gpu_w": 51}, "org.mozilla.firefox": {"w": 29, "cpu_w": 22, "gpu_w": 7},
                "org.example.Chat": {"w": 11, "cpu_w": 11, "gpu_w": 0}}})
        return ""
    def status(self): return {"state": "ACTIVE", "kwin": True, "idle": True, "lock": True, "sleep": True, "paused": False, "app": None}
    def call(self, *a): return True


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
    app = QApplication(sys.argv[:1])
    store = seed(os.path.join(tempfile.mkdtemp(), "p.sqlite3"))
    w = dashboard.MainWindow(store, FakeClient())
    w.resize(1100, 760)
    for dark in (False, True):
        for page, detail, period in (("overview", None, "day"), ("overview", None, "week"), ("apps", None, "day"),
                                     ("overview", "org.mozilla.firefox", "day"), ("categories", None, "day"),
                                     ("timeline", None, "day"), ("productivity", None, "day"), ("productivity", None, "week"), ("pc", None, "day"), ("pc", None, "month"), ("power", None, "day"), ("power", None, "week"), ("power", None, "month"), ("settings", None, "day")):
            store.set("theme", "dark" if dark else "light")
            w.apply_theme()
            w.picker.seg.select(period); w.navigate(page)
            if detail: w.open_detail(detail)
            w.show(); app.processEvents(); app.processEvents(); w.layout().activate(); app.processEvents()
            w.grab().save(os.path.join(out, f"{'dark' if dark else 'light'}-{page}{'-detail' if detail else ''}-{period}.png"))
    print(out)
