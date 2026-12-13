"""Headless collector: sensors -> Engine -> SQLite. Runs independently of the dashboard."""
import os
import subprocess
import sys
import time

from PySide6.QtCore import SLOT, ClassInfo, QCoreApplication, QObject, QProcess, QTimer, Slot
from PySide6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage

from .categories import Categories
from . import power as P
from . import power_attr as A
from . import pc_journal, power_report, prod_report, sensors
from . import x11 as x11mod
from .engine import Engine
from .store import DEFAULT_SETTINGS, Store

SERVICE, PATH, IFACE = "io.github.steptoweb7.ActivityMonitor.Collector", "/Collector", "io.github.steptoweb7.ActivityMonitor.Collector"
TICK_MS = 5000


def boot_id():
    try:
        return open("/proc/sys/kernel/random/boot_id").read().strip()
    except OSError:
        return None


@ClassInfo({"D-Bus Interface": IFACE})
class Collector(QObject):
    def __init__(self, store, categories):
        super().__init__()
        self.store = store
        self.engine = Engine(store, categories, session_id=f"s{os.getpid()}", boot_id=boot_id())
        self.session = QDBusConnection.sessionBus()
        self.system = QDBusConnection.systemBus()
        self.idle_proc = None
        self.env = sensors.detect(self._session_environ())
        self.backends = sensors.choose(self.env)
        self.x11 = None
        self.x11_timer = None
        self.idle_poll_timer = None
        self._x11_seq = 0
        self._last_focus_msg = 0.0
        self.redetect_timer = QTimer(self)
        self.redetect_timer.timeout.connect(self._redetect)
        self.redetect_timer.start(5000)
        self.idle_timeout = None
        self.sensors = {"kwin": False, "idle": False, "lock": False, "sleep": False}
        self.script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kwin_script.js")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.on_tick)
        self._last_script_load = 0
        # --- power monitoring: independent of foreground tracking (an idle/locked PC still draws power) ---
        self.power = None
        self.power_notes = []
        self.attr_tel = None
        self.attr_acc = None
        self.attr_live = None
        self.power_timer = QTimer(self)
        self.power_timer.timeout.connect(self.on_power_tick)
        self.report_timer = QTimer(self)
        self.report_timer.timeout.connect(self.check_reports)
        self.reports_dir = os.path.join(os.path.dirname(self.store.path), "reports")

    # --- startup ---
    def start(self):
        self.engine.start()
        self.session.registerObject(PATH, self, QDBusConnection.ExportAllSlots)
        self._connect_signals()
        self._init_lock_state()
        self._start_focus()
        self.apply_settings()
        self.prune()
        self.timer.start(TICK_MS)
        self.apply_power_settings()
        self.report_timer.start(3600_000)
        QTimer.singleShot(20_000, self.check_reports)

    def _connect_signals(self):
        self.sensors["lock"] = self.session.connect(
            "org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver",
            "ActiveChanged", self, SLOT("on_lock_changed(bool)"))
        self.session.connect("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver",
                             "ActiveChanged", self, SLOT("on_lock_changed(bool)"))        # GNOME
        self.sensors["sleep"] = self.system.connect(
            "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
            "PrepareForSleep", self, SLOT("on_prepare_for_sleep(bool)"))
        self.system.connect(
            "org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
            "org.freedesktop.DBus.Properties", "PropertiesChanged", self,
            SLOT("on_session_props(QString,QVariantMap,QStringList)"))
        self.session.connect("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                             "NameOwnerChanged", self, SLOT("on_name_owner(QString,QString,QString)"))

    def _init_lock_state(self):
        reply = QDBusInterface("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
                               "org.freedesktop.ScreenSaver", self.session).call("GetActive").arguments()
        if reply:
            self.engine.lock_changed(bool(reply[0]))
            self.engine.focus_known = False
        props = QDBusInterface("org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
                               "org.freedesktop.DBus.Properties", self.system)
        r = props.call("Get", "org.freedesktop.login1.Session", "Active").arguments()
        if r:
            v = r[0]
            v = v.value() if hasattr(v, "value") else v
            self.engine.session_active_changed(bool(v))

    # --- focus backends ---
    @staticmethod
    def _session_environ():
        """Our own environment, completed from the systemd user manager: at login this service can start before the
        desktop variables were imported into it."""
        env = dict(os.environ)
        if not (env.get("XDG_CURRENT_DESKTOP") and env.get("XDG_SESSION_TYPE")):
            try:
                out = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True,
                                     timeout=3).stdout
                for line in out.splitlines():
                    k, _, v = line.partition("=")
                    if k in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "DESKTOP_SESSION", "WAYLAND_DISPLAY", "DISPLAY"):
                        env.setdefault(k, v)
            except (OSError, subprocess.SubprocessError):
                pass
        return env

    def _redetect(self):
        """Every 5 s: pick up a desktop that became known late, and retry a focus sensor that failed to start."""
        env = sensors.detect(self._session_environ())
        if env != self.env:
            self.env, self.backends = env, sensors.choose(env)
            if self.x11_timer:
                self.x11_timer.stop()
                self.x11_timer = None
            self._start_focus()
            self.start_idle()
        elif self.backends.focus == "x11" and self.x11_timer is None:
            self._start_x11_focus()

    def _start_focus(self):
        f = self.backends.focus
        if f == "kwin":
            self._watch_kwin()
        elif f == "x11":
            self._start_x11_focus()
        else:
            # "gnome-extension" connects when the extension reports focus; None means no supported backend (N/A)
            self.engine.set_kwin_connected(False)

    def _x11_display(self):
        if self.x11 is None:
            self.x11 = x11mod.X11()
        return self.x11

    def _start_x11_focus(self):
        try:
            self._x11_display()
        except OSError as e:
            print("X11 focus sensor unavailable:", e, file=sys.stderr)
            self.engine.set_kwin_connected(False)
            return
        self.x11_timer = QTimer(self)
        self.x11_timer.timeout.connect(self._poll_x11_focus)
        self.x11_timer.start(1000)
        self._poll_x11_focus()

    def _poll_x11_focus(self):
        r = self.x11.focus()
        ok = r is not None
        self.sensors["kwin"] = ok
        self.engine.set_kwin_connected(ok)
        if ok:
            self._x11_seq += 1
            self.engine.focus_changed(r[0], r[1], r[2], seq=self._x11_seq, snapshot=True, source="x11")

    # --- KWin ---
    def _watch_kwin(self):
        iface = QDBusInterface("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", self.session)
        r = iface.call("NameHasOwner", "org.kde.KWin").arguments()
        if r and r[0]:
            self.load_kwin_script()
        else:
            self.engine.set_kwin_connected(False)

    @Slot(str, str, str)
    def on_name_owner(self, name, old, new):
        if name != "org.kde.KWin":
            return
        if new:
            self.load_kwin_script()  # KWin (re)started: reconnect and send a snapshot
        else:
            self.engine.set_kwin_connected(False)

    def load_kwin_script(self):
        scripting = QDBusInterface("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", self.session)
        scripting.call("unloadScript", "activity-monitor-collector")
        reply = scripting.call("loadScript", self.script_path, "activity-monitor-collector").arguments()
        ok = False
        if reply and int(reply[0]) >= 0:
            script = QDBusInterface("org.kde.KWin", f"/Scripting/Script{int(reply[0])}",
                                    "org.kde.kwin.Script", self.session)
            script.call("run")
            ok = True
        self.sensors["kwin"] = ok
        self.engine.set_kwin_connected(ok)
        return ok

    @Slot(int, bool, str, str, bool)
    def Focus(self, seq, snapshot, resource_class, desktop_file, normal):
        self.sensors["kwin"] = True
        self.engine.set_kwin_connected(True)
        self._last_focus_msg = time.monotonic()
        self.engine.focus_changed(resource_class, desktop_file, normal, seq=seq, snapshot=snapshot)

    @Slot(int, bool, str)
    def FocusTitle(self, seq, snapshot, title):
        """Title of the focused window (sent by the KWin script for browsers only); stored only when enabled."""
        self.engine.title_changed(title, seq=seq, snapshot=snapshot)

    # --- lock / sleep / session ---
    @Slot(bool)
    def on_lock_changed(self, locked):
        self.engine.lock_changed(locked)

    @Slot(bool)
    def on_prepare_for_sleep(self, going_to_sleep):
        self.engine.suspend_changed(going_to_sleep)  # close the interval BEFORE the suspend
        if self.power:
            self.power.suspend(going_to_sleep)       # flush before sleep; sleep becomes a gap, never zero
        if self.attr_acc:
            self.attr_acc.flush()
            self.attr_tel.prev = None
            self.attr_live = None
        if not going_to_sleep:
            QTimer.singleShot(8000, self.import_pc_history)   # the sleep just ended: pick it up from the journal

    @Slot(str, "QVariantMap", "QStringList")
    def on_session_props(self, iface, changed, _invalidated):
        if "Active" in changed:
            self.engine.session_active_changed(bool(changed["Active"]))
        if "LockedHint" in changed:          # logind: works on every desktop that reports its lock state
            self.engine.lock_changed(bool(changed["LockedHint"]))

    # --- idle ---
    def start_idle(self):
        self.stop_idle()
        timeout = int(self.store.get("idle_threshold_s")) * 1000
        self.idle_timeout = timeout
        b = self.backends.idle
        if b in ("mutter", "x11"):
            self._start_idle_poll(b, timeout)
            return
        if b != "wayland":
            self.sensors["idle"] = False
            self.engine.set_idle_available(False)       # N/A: counted without idle detection, disclosed in the UI
            return
        p = QProcess(self)
        p.setProgram(sys.executable)
        p.setArguments(["-m", "activity_monitor.idle_helper", str(timeout)])
        p.setWorkingDirectory(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        p.readyReadStandardOutput.connect(self._read_idle)
        p.finished.connect(self._idle_died)
        self.idle_proc = p
        p.start()

    def _start_idle_poll(self, backend, timeout):
        if backend == "mutter":
            iface = QDBusInterface("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
                                   "org.gnome.Mutter.IdleMonitor", self.session)

            def read():
                reply = iface.call("GetIdletime")
                args = reply.arguments()
                return int(args[0]) if reply.type() == QDBusMessage.ReplyMessage and args else None
        else:
            try:
                read = self._x11_display().idle_ms
            except OSError:
                read = lambda: None

        def ok_changed(ok):
            self.sensors["idle"] = ok
            self.engine.set_idle_available(ok)
            if ok:
                self.engine.idle_changed(False)

        poller = sensors.IdlePoller(read, timeout, lambda: self.engine.idle_changed(True),
                                    lambda: self.engine.idle_changed(False), lambda: ok_changed(False))

        def tick():
            was = poller.ok
            poller.poll()
            if poller.ok and was is not True:
                ok_changed(True)

        self.idle_poll_timer = QTimer(self)
        self.idle_poll_timer.timeout.connect(tick)
        self.idle_poll_timer.start(2000)
        tick()

    def stop_idle(self):
        if self.idle_poll_timer:
            self.idle_poll_timer.stop()
            self.idle_poll_timer.deleteLater()
            self.idle_poll_timer = None
        if self.idle_proc:
            self.idle_proc.finished.disconnect(self._idle_died)
            self.idle_proc.kill()
            self.idle_proc = None

    def _read_idle(self):
        for raw in bytes(self.idle_proc.readAllStandardOutput()).decode(errors="replace").splitlines():
            line = raw.strip()
            if line.startswith("READY"):
                self.sensors["idle"] = True
                self.engine.set_idle_available(True)
                self.engine.idle_changed(False)
            elif line == "IDLE":
                self.engine.idle_changed(True)
            elif line == "RESUME":
                self.engine.idle_changed(False)
            elif line.startswith("ERROR"):
                self.sensors["idle"] = False
                self.engine.set_idle_available(False)

    def _idle_died(self, *_):
        self.sensors["idle"] = False
        self.engine.set_idle_available(False)
        QTimer.singleShot(5000, self.start_idle)  # reconnect before recording again

    # --- periodic ---
    def on_tick(self):
        self.engine.tick()
        if (self.backends.focus == "gnome-extension" and self.sensors["kwin"]
                and time.monotonic() - self._last_focus_msg > 8):   # the extension reports every 2 s
            self.sensors["kwin"] = False
            self.engine.set_kwin_connected(False)
        if self.engine.needs_snapshot and self.sensors["kwin"] and self.backends.focus == "kwin":
            now = self.engine.clock.mono_ms()
            if now - self._last_script_load > 3000:
                self._last_script_load = now
                self.load_kwin_script()  # re-running the script sends a fresh focus snapshot

    # --- power ---
    def apply_power_settings(self):
        g = self.store.get
        want = g("power_source") if g("power_enabled") else "off"
        interval = max(1, min(30, int(g("power_interval_s") or 5)))
        cal = float(g("power_calibration") or 1.0)
        if self.power is not None:
            self.power.shutdown()
        provider, self.power_notes = P.discover(want)
        self.power = P.PowerRecorder(self.store, provider, self.engine.clock, boot_id(), interval, None, cal) \
            if provider else None
        self.power_timer.stop()
        if self.attr_acc:
            self.attr_acc.flush()
        self.attr_tel = self.attr_acc = self.attr_live = None
        if self.power:
            try:
                self.attr_tel, self.attr_acc = A.Telemetry(), A.Accumulator(self.store)
                self.power_notes += self.attr_tel.notes
            except Exception as e:
                print("app attribution unavailable:", e, file=sys.stderr)
            self.power_timer.start(interval * 1000)
            self.power.prune(int(g("power_raw_days") or 30))

    def on_power_tick(self):
        try:
            live = self.power.sample()
        except Exception as e:  # never let a sensor problem touch activity tracking
            print("power sample failed:", e, file=sys.stderr)
            return
        try:
            self.attribute(live)
        except Exception as e:
            print("app attribution failed:", e, file=sys.stderr)

    def attribute(self, live):
        """Estimate per-app power for the interval that just ended; never raises into the sampler."""
        if self.attr_tel is None:
            return
        import time
        if live is None:
            self.attr_tel.prev = None                 # sensor lost: no attribution across the gap
            self.attr_live = None
            return
        utc, dc, ac, _q = live
        res = self.attr_tel.tick(time.monotonic())
        if res is None or res["dt"] > 3 * max(1, self.power.interval_s):
            return
        per, un, scaled = A.split_energy(dc, ac, res["cpu_w"], res["cpu_shares"], res["gpus"])
        self.attr_acc.add(utc, res["dt"], per, un, P.hour_start_ms)
        self.attr_live = {"utc_ms": utc, "ac_w": ac, "unattributed_w": un, "scaled": scaled,
                          "cpu_telemetry": res["cpu_w"] is not None,
                          "apps": {a: {"w": c + g, "cpu_w": c, "gpu_w": g} for a, (c, g) in per.items()}}

    @Slot(result=str)
    def PowerLiveApps(self):
        import json
        return json.dumps(self.attr_live)

    def import_pc_history(self):
        """Boots/shutdowns/restarts/sleeps from the systemd journal (real history); failure is logged, never raised."""
        try:
            pc_journal.import_history(self.store, boot_id())
        except Exception as e:
            print("journal import failed:", e, file=sys.stderr)

    def check_prod_reports(self):
        if not self.store.get("prod_reports"):
            return
        try:
            made = prod_report.ensure_reports(self.store, self.reports_dir)
        except Exception as e:
            print("productivity report failed:", e, file=sys.stderr)
            return
        for p in made:
            if self.store.get("prod_notify"):
                import shutil, subprocess
                if shutil.which("notify-send"):
                    from .usage import fmt_duration
                    score = "no score" if p["score"] is None else f'score {p["score"]}/100'
                    subprocess.Popen(["notify-send", "-a", "Activity", "Weekly productivity report",
                                      f'{p["period_start"]} – {p["period_end"]}: {score}, productive {fmt_duration(p["productive_ms"])}'])

    @Slot(str, result=str)
    def ProdGenerateReport(self, monday_iso):
        from datetime import date
        p = prod_report.generate(self.store, date.fromisoformat(monday_iso), self.reports_dir, manual=True)
        return p["file"] if p else ""

    def check_reports(self):
        self.import_pc_history()
        self.check_prod_reports()
        if not self.store.get("power_reports"):
            return
        try:
            made = power_report.ensure_reports(self.store, self.reports_dir,
                                               calibration=float(self.store.get("power_calibration") or 1.0))
        except Exception as e:
            print("report failed:", e, file=sys.stderr)
            return
        for p in made:
            if self.store.get("power_notify"):
                import shutil, subprocess
                if shutil.which("notify-send"):
                    cost = "cost unavailable" if p["cost"] is None else f'{p["cost"]} {self.store.get("currency") or "USD"}'
                    subprocess.Popen(["notify-send", "-a", "Activity", "Weekly power report",
                                      f'{p["period_start"]} – {p["period_end"]}: {p["energy_kwh"]:.2f} kWh, {cost}'])

    @Slot(str, result=str)
    def PowerAddTariff(self, tariff_json):
        """JSON {valid_from_ms, valid_to_ms|null, price_per_kwh, vat_included, daily_fee|null, confirmed, source}."""
        import json
        t = json.loads(tariff_json)
        rows = self.store.con.execute("SELECT id,valid_from_ms,valid_to_ms FROM power_tariffs").fetchall()
        # a new tariff closes the open-ended one before it (history is kept, never overwritten)
        existing, closes = [], []
        for tid, vf, vt in rows:
            if vt is None and vf < t["valid_from_ms"] and not t.get("valid_to_ms"):
                closes.append(tid)
                vt = t["valid_from_ms"]
            existing.append(dict(valid_from_ms=vf, valid_to_ms=vt))
        err = P.validate_new_tariff(existing, t)
        if err:
            return err
        for tid in closes:
            self.store.con.execute("UPDATE power_tariffs SET valid_to_ms=? WHERE id=?", (t["valid_from_ms"], tid))
        self.store.con.execute(
            "INSERT INTO power_tariffs(valid_from_ms,valid_to_ms,price_per_kwh,vat_included,daily_fee,confirmed,source) "
            "VALUES(?,?,?,?,?,?,?)", (t["valid_from_ms"], t.get("valid_to_ms"), str(t["price_per_kwh"]),
                                      int(t.get("vat_included", 1)), t.get("daily_fee"), int(t.get("confirmed", 0)),
                                      (t.get("source") or "user")[:80]))
        if self.power:
            self.power.reload_tariffs()
        return ""

    @Slot(int)
    def PowerDeleteTariff(self, tariff_id):
        self.store.con.execute("DELETE FROM power_tariffs WHERE id=?", (tariff_id,))
        if self.power:
            self.power.reload_tariffs()

    @Slot()
    def PowerRecalculateCosts(self):
        """Explicit correction only: rebuild stored bucket costs from the current tariff history."""
        if self.power:
            self.power.recalc_costs()

    @Slot(str, result=str)
    def PowerGenerateReport(self, monday_iso):
        from datetime import date
        p = power_report.generate(self.store, date.fromisoformat(monday_iso), self.reports_dir, manual=True,
                                  calibration=float(self.store.get("power_calibration") or 1.0))
        return p["file"] if p else ""

    @Slot(result=str)
    def PowerDiagnostics(self):
        import json
        pr = self.power.provider if self.power else None
        return json.dumps({"source": None if pr is None else {"kind": pr.kind, "model": pr.model, "scope": pr.scope,
                                                               "ac": pr.ac, "lines": pr.diagnostics()},
                           "notes": self.power_notes, "last_error": self.power.last_error if self.power else None})

    def apply_settings(self):
        self.engine.set_exclusions(self.store.get("exclusions") or [])
        tabs_on = bool(self.store.get("track_browser_tabs"))
        changed = tabs_on != self.engine.track_tabs
        self.engine.set_track_tabs(tabs_on)
        if changed and self.sensors.get("kwin"):
            self.load_kwin_script()          # re-sends focus and title so the open interval gets its label
        want = int(self.store.get("idle_threshold_s")) * 1000
        if self.idle_proc is None or want != self.idle_timeout:
            self.start_idle()
        paused = bool(self.store.get("paused"))
        if paused != self.engine.paused:
            self.engine.pause_changed(paused)

    # --- control API for the dashboard ---
    @Slot()
    def Reload(self):
        self.apply_settings()

    @Slot(str, str)
    def SetSetting(self, key, value_json):
        """Only whitelisted keys; the dashboard is read-only and goes through here (single writer)."""
        import json
        if key in DEFAULT_SETTINGS and key != "paused":
            self.store.set(key, json.loads(value_json))
            self.apply_settings()
            self.prune()
            if key.startswith("power_"):
                self.apply_power_settings()

    @Slot()
    def DeleteHistory(self):
        self.engine.shutdown()
        self.store.delete_history()
        self.engine._apply("history-deleted")

    def prune(self):
        days = int(self.store.get("retention_days") or 0)
        if days > 0:
            self.store.prune(self.engine.clock.utc_ms() - days * 86_400_000)

    @Slot(bool)
    def SetPaused(self, paused):
        self.store.set("paused", paused)
        self.engine.pause_changed(paused)

    @Slot(result=str)
    def Status(self):
        e = self.engine
        import json
        return json.dumps({"state": e.state, "kwin": self.sensors["kwin"], "idle": self.sensors["idle"],
                           "environment": {"desktop": self.env.desktop, "session": self.env.session},
                           "focus_backend": self.backends.focus, "idle_backend": self.backends.idle,
                           "lock": self.sensors["lock"], "sleep": self.sensors["sleep"],
                           "paused": e.paused, "app": e.focus.app_id if e.focus else None,
                           "power": None if not self.power else {"kind": self.power.provider.kind,
                                                                 "error": self.power.last_error}})

    def shutdown(self):
        if self.attr_acc:
            self.attr_acc.flush()
        if self.power:
            self.power.shutdown()
        self.stop_idle()
        self.engine.shutdown()


def main():
    app = QCoreApplication(sys.argv)
    app.setApplicationName("Activity Collector")
    bus = QDBusConnection.sessionBus()
    if not bus.registerService(SERVICE):
        print("collector already running", file=sys.stderr)
        return 0
    store = Store()
    c = Collector(store, Categories())
    app.aboutToQuit.connect(c.shutdown)
    import signal
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    t = QTimer()
    t.start(500)  # lets Python handle signals
    t.timeout.connect(lambda: None)
    c.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
