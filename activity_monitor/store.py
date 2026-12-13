"""SQLite storage per Activity_Technical_Specification §07: intervals, checkpoints, settings.

Single writer (the collector); the dashboard opens the same file with readonly=True.
"""
import csv
import json
import os
import shutil
import sqlite3
import time
from collections import namedtuple

from .categories import CATEGORIES

SCHEMA_VERSION = 5
Interval = namedtuple("Interval", "start end app_id domain category_id")  # UTC ms, half-open [start,end)

_V1 = """
CREATE TABLE IF NOT EXISTS categories(id TEXT PRIMARY KEY, name TEXT, color TEXT);
CREATE TABLE IF NOT EXISTS apps(id TEXT PRIMARY KEY, name TEXT, desktop_id TEXT, category_id TEXT, icon TEXT);
CREATE TABLE IF NOT EXISTS intervals(
    id INTEGER PRIMARY KEY, session_id TEXT NOT NULL,
    app_id TEXT NOT NULL REFERENCES apps(id), domain TEXT,
    category_id TEXT NOT NULL REFERENCES categories(id),
    start_utc_ms INTEGER NOT NULL, end_utc_ms INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL CHECK(duration_ms >= 0), boot_id TEXT, source TEXT,
    CHECK(end_utc_ms >= start_utc_ms));
CREATE TABLE IF NOT EXISTS checkpoints(session_id TEXT PRIMARY KEY, app_id TEXT, domain TEXT,
    start_utc_ms INTEGER, last_utc_ms INTEGER, elapsed_ms INTEGER, boot_id TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_iv_time ON intervals(start_utc_ms, end_utc_ms);
CREATE INDEX IF NOT EXISTS ix_iv_app ON intervals(app_id, start_utc_ms);
CREATE INDEX IF NOT EXISTS ix_iv_domain ON intervals(domain, start_utc_ms);
CREATE TABLE IF NOT EXISTS transitions(id INTEGER PRIMARY KEY, utc_ms INTEGER, state TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS gaps(id INTEGER PRIMARY KEY, start_utc_ms INTEGER, end_utc_ms INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS notification_counts(day TEXT, hour INTEGER, app_id TEXT, n INTEGER,
    PRIMARY KEY(day, hour, app_id));
"""

# Power usage & cost. Cost is stored in the user's configured currency as REAL; tariffs keep decimal strings.
_V5 = """
ALTER TABLE power_tariffs RENAME COLUMN ron_per_kwh TO price_per_kwh;
ALTER TABLE power_buckets RENAME COLUMN cost_ron TO cost;
"""

_V4 = """
CREATE TABLE IF NOT EXISTS pc_boots(boot_id TEXT PRIMARY KEY, start_ms INTEGER NOT NULL, end_ms INTEGER, end_kind TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pc_sleeps(boot_id TEXT NOT NULL, start_ms INTEGER NOT NULL, end_ms INTEGER, kind TEXT NOT NULL,
  PRIMARY KEY(boot_id, start_ms));
CREATE TABLE IF NOT EXISTS prod_reports(period_start TEXT NOT NULL, period_end TEXT NOT NULL, generated_at INTEGER NOT NULL,
  revision INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(period_start, revision));
"""

_V3 = """
CREATE TABLE IF NOT EXISTS power_apps(start_utc_ms INTEGER NOT NULL, app_id TEXT NOT NULL, wh REAL NOT NULL,
  cpu_wh REAL NOT NULL DEFAULT 0, gpu_wh REAL NOT NULL DEFAULT 0, PRIMARY KEY(start_utc_ms, app_id)) WITHOUT ROWID;
"""

_V2 = """
CREATE TABLE IF NOT EXISTS power_sources(id TEXT PRIMARY KEY, kind TEXT NOT NULL, device_key TEXT,
    scope TEXT NOT NULL, model TEXT);
CREATE TABLE IF NOT EXISTS power_samples(id INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES power_sources(id), boot_id TEXT, utc_ms INTEGER NOT NULL,
    mono_ns INTEGER NOT NULL, watts REAL NOT NULL CHECK(watts >= 0), counter_wh REAL, quality TEXT,
    UNIQUE(source_id, boot_id, mono_ns));
CREATE INDEX IF NOT EXISTS ix_ps_time ON power_samples(utc_ms);
CREATE TABLE IF NOT EXISTS power_segments(id INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES power_sources(id), start_utc_ms INTEGER NOT NULL,
    end_utc_ms INTEGER NOT NULL, energy_wh REAL NOT NULL CHECK(energy_wh >= 0), method TEXT, quality TEXT,
    curve_version TEXT, covered_s REAL NOT NULL, peak_w REAL,
    CHECK(end_utc_ms > start_utc_ms), UNIQUE(source_id, start_utc_ms));
CREATE INDEX IF NOT EXISTS ix_pseg_time ON power_segments(start_utc_ms, end_utc_ms);
CREATE TABLE IF NOT EXISTS power_gaps(id INTEGER PRIMARY KEY, start_utc_ms INTEGER NOT NULL,
    end_utc_ms INTEGER NOT NULL, reason TEXT);
CREATE TABLE IF NOT EXISTS power_tariffs(id INTEGER PRIMARY KEY, valid_from_ms INTEGER NOT NULL,
    valid_to_ms INTEGER, ron_per_kwh TEXT NOT NULL, vat_included INTEGER NOT NULL DEFAULT 1,
    daily_fee TEXT, confirmed INTEGER NOT NULL DEFAULT 0, source TEXT);
CREATE TABLE IF NOT EXISTS power_buckets(start_utc_ms INTEGER PRIMARY KEY, end_utc_ms INTEGER NOT NULL,
    energy_wh REAL NOT NULL, covered_s REAL NOT NULL, peak_w REAL, cost_ron REAL, quality TEXT);
CREATE TABLE IF NOT EXISTS power_reports(period_start TEXT NOT NULL, period_end TEXT NOT NULL,
    generated_at INTEGER NOT NULL, revision INTEGER NOT NULL DEFAULT 1, payload TEXT NOT NULL,
    PRIMARY KEY(period_start, revision));
"""

DEFAULT_SETTINGS = {
    "theme": "system",          # system | light | dark
    "idle_threshold_s": 300,    # default 5 minutes
    "exclusions": [],           # app ids the user excluded
    "retention_days": 0,        # 0 = keep forever
    "paused": False,
    "track_browser_tabs": False,  # store the active tab title of browsers (KDE only); off by default
    "media_mode": False,        # optional foreground-media extension; off by default
    # --- Power Usage & Cost ---
    "power_enabled": True,
    "power_source": "auto",        # auto | psu | off
    "power_interval_s": 5,         # 1-30
    "power_calibration": 1.0,      # multiplier against a wall meter
    "power_reports": True,         # weekly report after local Monday 00:00
    "power_notify": True,
    "power_raw_days": 30,
    "currency": "USD",             # ISO code shown next to prices; any code the user types
    # --- Productivity Insights ---
    "prod_classes": {"dev": "productive", "ai": "productive", "browser": "neutral", "other": "neutral",
                     "games": "distracting", "media": "distracting", "social": "distracting"},
    "prod_goal_productive_min": 240,     # daily goal: at least this much productive time
    "prod_goal_distracting_min": 120,    # daily goal: at most this much distracting time
    "prod_reports": True,
    "prod_notify": True,
}


def data_dir():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    path = os.path.join(base, "activity-monitor")
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def default_db_path():
    return os.path.join(data_dir(), "activity.sqlite3")


def now_utc_ms():
    return int(time.time() * 1000)


class Store:
    def __init__(self, path=None, readonly=False):
        self.path, self.readonly = path or default_db_path(), readonly
        existed = os.path.exists(self.path)
        self.con = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.execute("PRAGMA busy_timeout=5000")
        if readonly:
            self.con.execute("PRAGMA query_only=ON")
        else:
            self.con.execute("PRAGMA journal_mode=WAL")
            os.chmod(self.path, 0o600)
            if existed and self.version() and self.version() < SCHEMA_VERSION:
                self.backup()
            self._migrate()
        self._last_end = {}  # session_id -> end of the last written interval (overlap guard)

    # --- schema ---
    def version(self):
        return self.con.execute("PRAGMA user_version").fetchone()[0]

    def backup(self):
        dest = f"{self.path}.bak-v{self.version()}-{int(time.time())}"
        shutil.copy2(self.path, dest)
        return dest

    def _migrate(self):
        v = self.version()
        if v >= SCHEMA_VERSION:
            return
        if v < 1:
            self._run_migration(_V1, 1)
        if v < 2:
            self._run_migration(_V2, 2)
        if v < 3:
            self._run_migration(_V3, 3)
        if v < 4:
            self._run_migration(_V4, 4)
        if v < 5:
            self._run_migration(_V5, 5)

    def _run_migration(self, script, version):
        for cid, (name, color) in CATEGORIES.items():
            if version == 1:
                script += f"INSERT OR IGNORE INTO categories(id,name,color) VALUES('{cid}','{name}','{color}');\n"
        self.con.executescript("BEGIN;\n" + script + f"PRAGMA user_version={version};\nCOMMIT;")

    # --- settings ---
    def get(self, key, default=None):
        row = self.con.execute("SELECT value_json FROM settings WHERE key=?", (key,)).fetchone()
        if row:
            try:
                return json.loads(row[0])
            except ValueError:
                pass
        return DEFAULT_SETTINGS.get(key) if default is None else default

    def set(self, key, value):
        self.con.execute("INSERT INTO settings(key,value_json) VALUES(?,?) "
                         "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                         (key, json.dumps(value)))

    # --- apps ---
    def upsert_app(self, ident, category_id):
        """Register/refresh an app; its category is only set the first time (history is stable)."""
        self.con.execute(
            "INSERT INTO apps(id,name,desktop_id,category_id,icon) VALUES(?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET icon=excluded.icon, "
            "name=CASE WHEN excluded.name = excluded.id THEN apps.name ELSE excluded.name END",
            (ident.app_id, ident.name, ident.desktop_id, category_id, ident.icon))

    def apps(self):
        return {r[0]: dict(name=r[1], desktop_id=r[2], category_id=r[3], icon=r[4])
                for r in self.con.execute("SELECT id,name,desktop_id,category_id,icon FROM apps")}

    def recategorize(self, app_id, category_id, rewrite_history=False):
        self.con.execute("UPDATE apps SET category_id=? WHERE id=?", (category_id, app_id))
        if rewrite_history:
            self.con.execute("UPDATE intervals SET category_id=? WHERE app_id=?", (category_id, app_id))

    # --- intervals ---
    def insert_interval(self, session_id, app_id, domain, category_id, start_ms, end_ms,
                        boot_id=None, source="live"):
        """Insert [start,end). Clamps against the previous interval of the session so intervals never
        overlap; returns False when nothing is left to store."""
        start_ms = max(start_ms, self._last_end.get(session_id, start_ms))
        if end_ms <= start_ms:
            return False
        self.con.execute(
            "INSERT INTO intervals(session_id,app_id,domain,category_id,start_utc_ms,end_utc_ms,"
            "duration_ms,boot_id,source) VALUES(?,?,?,?,?,?,?,?,?)",
            (session_id, app_id, domain, category_id, start_ms, end_ms, end_ms - start_ms, boot_id, source))
        self._last_end[session_id] = end_ms
        return True

    def write_checkpoint(self, session_id, app_id, domain, start_ms, last_ms, elapsed_ms, boot_id):
        self.con.execute(
            "INSERT INTO checkpoints VALUES(?,?,?,?,?,?,?) ON CONFLICT(session_id) DO UPDATE SET "
            "app_id=excluded.app_id, domain=excluded.domain, start_utc_ms=excluded.start_utc_ms, "
            "last_utc_ms=excluded.last_utc_ms, elapsed_ms=excluded.elapsed_ms, boot_id=excluded.boot_id",
            (session_id, app_id, domain, start_ms, last_ms, elapsed_ms, boot_id))

    def clear_checkpoint(self, session_id):
        self.con.execute("DELETE FROM checkpoints WHERE session_id=?", (session_id,))

    def close_interval(self, session_id, app_id, domain, category_id, start_ms, end_ms, boot_id, source):
        """Store the finished interval and drop its checkpoint atomically."""
        self.con.execute("BEGIN IMMEDIATE")
        try:
            self.insert_interval(session_id, app_id, domain, category_id, start_ms, end_ms, boot_id, source)
            self.clear_checkpoint(session_id)
            self.con.execute("COMMIT")
        except Exception:
            self.con.execute("ROLLBACK")
            raise

    def recover_checkpoints(self):
        """After a crash: keep only what the last checkpoint confirmed (never extend to restart)."""
        n = 0
        rows = self.con.execute("SELECT session_id,app_id,domain,start_utc_ms,elapsed_ms,boot_id "
                                "FROM checkpoints").fetchall()
        apps = self.apps()
        for sid, app, dom, start, elapsed, boot in rows:
            cat = (apps.get(app) or {}).get("category_id") or "other"
            if app and start is not None and elapsed and elapsed > 0:
                self.con.execute("BEGIN IMMEDIATE")
                self.insert_interval(sid, app, dom, cat, start, start + elapsed, boot, "recovered")
                self.clear_checkpoint(sid)
                self.con.execute("COMMIT")
                n += 1
            else:
                self.clear_checkpoint(sid)
        return n

    def intervals_between(self, a_ms, b_ms, include_open=True):
        """Intervals overlapping [a,b): start < b and end > a, plus the open (checkpointed) one."""
        rows = [Interval(*r) for r in self.con.execute(
            "SELECT start_utc_ms,end_utc_ms,app_id,domain,category_id FROM intervals "
            "WHERE start_utc_ms < ? AND end_utc_ms > ? ORDER BY start_utc_ms", (b_ms, a_ms))]
        if include_open:
            apps = self.apps()
            for app, dom, start, last in self.con.execute(
                    "SELECT app_id,domain,start_utc_ms,last_utc_ms FROM checkpoints"):
                if app and start is not None and last and start < b_ms and last > a_ms:
                    rows.append(Interval(start, last, app, dom, (apps.get(app) or {}).get("category_id") or "other"))
        return rows

    def first_data_ms(self):
        row = self.con.execute("SELECT MIN(start_utc_ms) FROM intervals").fetchone()
        started = self.get("tracking_started_utc_ms", 0) or None
        vals = [v for v in (row[0], started) if v]
        return min(vals) if vals else None

    # --- gaps / transitions ---
    def add_gap(self, start_ms, end_ms, reason):
        if end_ms > start_ms:
            self.con.execute("INSERT INTO gaps(start_utc_ms,end_utc_ms,reason) VALUES(?,?,?)",
                             (start_ms, end_ms, reason))

    def gaps_between(self, a_ms, b_ms):
        return list(self.con.execute(
            "SELECT start_utc_ms,end_utc_ms,reason FROM gaps WHERE start_utc_ms < ? AND end_utc_ms > ?",
            (b_ms, a_ms)))

    def log_transition(self, utc_ms, state, reason):
        self.con.execute("INSERT INTO transitions(utc_ms,state,reason) VALUES(?,?,?)", (utc_ms, state, reason))
        self.con.execute("DELETE FROM transitions WHERE id < (SELECT MAX(id) FROM transitions) - 5000")

    # --- maintenance ---
    def prune(self, before_ms):
        self.con.execute("DELETE FROM intervals WHERE end_utc_ms < ?", (before_ms,))
        self.con.execute("DELETE FROM gaps WHERE end_utc_ms < ?", (before_ms,))

    def delete_history(self):
        for t in ("intervals", "checkpoints", "gaps", "transitions", "notification_counts"):
            self.con.execute(f"DELETE FROM {t}")
        self._last_end.clear()

    def export_csv(self, path):
        """Raw intervals; sums of duration_ms equal the dashboard's raw totals."""
        names = self.apps()
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["start_utc_ms", "end_utc_ms", "duration_ms", "app_id", "app", "domain", "category"])
            for s, e, app, dom, cat in self.con.execute(
                    "SELECT start_utc_ms,end_utc_ms,app_id,domain,category_id FROM intervals ORDER BY start_utc_ms"):
                w.writerow([s, e, e - s, app, (names.get(app) or {}).get("name", app), dom or "", cat])
        return path
