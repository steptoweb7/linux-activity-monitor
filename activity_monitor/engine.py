"""Activity state machine. Pure Python, no Qt: sensors feed events in, the engine
decides whether the user is ACTIVE and records half-open intervals [start,end) through the Store.

Only ACTIVE produces usage. Durations come from the monotonic clock; UTC wall time is only for labels.
"""
import time

from . import identity, tabs

PAUSED, SUSPENDED, LOCKED, INACTIVE_SESSION = "PAUSED", "SUSPENDED", "LOCKED", "INACTIVE_SESSION"
DISPLAY_OFF, UNKNOWN, IDLE, EXCLUDED, ACTIVE = "DISPLAY_OFF", "UNKNOWN", "IDLE", "EXCLUDED", "ACTIVE"

CHECKPOINT_MS = 10_000      # durable checkpoint at most every 10 s
STALL_MS = 30_000           # a tick this late means the process was frozen: never bridge it
CLOCK_JUMP_MS = 2_000


class SystemClock:
    def mono_ms(self):
        return time.monotonic_ns() // 1_000_000

    def utc_ms(self):
        return time.time_ns() // 1_000_000


class _Open:
    __slots__ = ("app", "category", "start_m", "start_u", "tab")

    def __init__(self, app, category, start_m, start_u, tab=None):
        self.app, self.category, self.start_m, self.start_u, self.tab = app, category, start_m, start_u, tab


class Engine:
    def __init__(self, store, categories, clock=None, session_id="s", boot_id=None):
        self.store, self.cats, self.clock = store, categories, clock or SystemClock()
        self.session_id, self.boot_id = session_id, boot_id
        # independent flags (an unlock must not clear a suspend or a pause)
        self.paused = bool(store.get("paused"))
        self.suspended = self.locked = self.display_off = False
        self.session_active = True
        self.idle = False
        self.idle_available = True       # false -> counting without idle detection (disclosed in the UI)
        self.kwin_connected = False
        self.focus_known = False         # fresh snapshot after start / resume / unlock / reconnect
        self.focus = None                # identity.Identity | None
        self.focus_normal = True
        self.focus_title = None          # title of the focused window, kept only for browsers
        self.track_tabs = bool(store.get("track_browser_tabs"))
        self.exclusions = {e.lower() for e in store.get("exclusions") or []}
        self._seq = {}
        self._open = None
        self.state = UNKNOWN
        self._last_tick_m = self.clock.mono_ms()
        self._last_tick_u = self.clock.utc_ms()
        self._cat = {}                   # app id -> category id
        self.needs_snapshot = True       # collector polls this and re-sends focus (resume/unlock)

    # --- lifecycle ---
    def start(self):
        """Recover a crashed run (only to the last checkpoint) and record downtime as a gap."""
        recovered = self.store.recover_checkpoints()
        u = self.clock.utc_ms()
        last_alive = self.store.get("last_alive_ms", 0)
        if last_alive and u > last_alive:
            self.store.add_gap(last_alive, u, "collector-down")
        if not self.store.get("tracking_started_utc_ms", 0):
            self.store.set("tracking_started_utc_ms", u)
        self.store.set("last_alive_ms", u)
        self.store.log_transition(u, UNKNOWN, f"collector-start recovered={recovered}")
        return recovered

    def shutdown(self):
        m, u = self.clock.mono_ms(), self.clock.utc_ms()
        self._close(m, u, "shutdown")
        self.store.set("last_alive_ms", u)
        self.store.log_transition(u, "STOPPED", "shutdown")

    # --- state ---
    def compute_state(self):
        if self.paused:
            return PAUSED
        if self.suspended:
            return SUSPENDED
        if self.locked:
            return LOCKED
        if not self.session_active:
            return INACTIVE_SESSION
        if self.display_off:
            return DISPLAY_OFF
        if not self.kwin_connected or not self.focus_known:
            return UNKNOWN
        if self.idle and self.idle_available:
            return IDLE
        if self.focus is None or not self.focus_normal:
            return EXCLUDED
        if identity.is_builtin_excluded(self.focus.app_id) or self.focus.app_id.lower() in self.exclusions:
            return EXCLUDED
        return ACTIVE

    def _apply(self, reason):
        m, u = self.clock.mono_ms(), self.clock.utc_ms()
        state = self.compute_state()
        if state != self.state:
            self.store.log_transition(u, state, reason)
            self.state = state
        target = self.focus.app_id if state == ACTIVE else None
        tab = self._tab_label() if target else None
        cur = self._open
        if cur and (target is None or target != cur.app or tab != cur.tab):
            self._close(m, u, reason)  # always close the old interval before opening a new one
        if target and self._open is None:
            self._open = _Open(target, self._cat.get(target, "other"), m, u, tab)
            self._last_tick_m, self._last_tick_u = m, u  # a fresh interval never inherits a stale tick

    def _close(self, m, u, reason, end_m=None):
        cur = self._open
        if cur is None:
            return
        self._open = None
        end_m = m if end_m is None else end_m
        dur = max(end_m - cur.start_m, 0)
        source = reason
        if end_m == m and abs((u - cur.start_u) - dur) > CLOCK_JUMP_MS:
            source = "clock-jump"  # wall clock moved inside the interval: monotonic duration wins
        self.store.close_interval(self.session_id, cur.app, cur.tab, cur.category,
                                  cur.start_u, cur.start_u + dur, self.boot_id, source)

    # --- periodic ---
    def tick(self):
        """Called every few seconds: checkpoint, stall/clock-jump guards."""
        m, u = self.clock.mono_ms(), self.clock.utc_ms()
        dm, du = m - self._last_tick_m, u - self._last_tick_u
        cur = self._open
        if cur and dm > STALL_MS:
            # process was frozen: close at the last tick, mark a gap, wait for a fresh snapshot
            self._close(m, u, "stall", end_m=self._last_tick_m)
            self.store.add_gap(self._last_tick_u, u, "stall")
            self.focus_known, self.needs_snapshot = False, True
            self._apply("stall")
        elif cur and abs(du - dm) > CLOCK_JUMP_MS:
            # wall clock jumped: split at the previous tick, continue with the new wall mapping
            self._close(m, u, "clock-jump", end_m=self._last_tick_m)
            self.store.add_gap(self._last_tick_u, u, "clock-jump")
            self._apply("clock-jump")
        cur = self._open
        if cur:
            elapsed = m - cur.start_m
            self.store.write_checkpoint(self.session_id, cur.app, cur.tab, cur.start_u,
                                        cur.start_u + elapsed, elapsed, self.boot_id)
        self.store.set("last_alive_ms", u)
        self._last_tick_m, self._last_tick_u = m, u

    # --- events ---
    def _accept(self, source, seq, snapshot=False):
        if seq is None:
            return True
        if snapshot:
            self._seq[source] = seq
            return True
        if seq <= self._seq.get(source, -1):
            return False  # stale / duplicate / out of order
        self._seq[source] = seq
        return True

    def focus_changed(self, resource_class, desktop_file, normal=True, seq=None, snapshot=False, source="kwin"):
        if not self._accept(source, seq, snapshot):
            return
        ident = identity.resolve(resource_class, desktop_file) if normal else None
        if ident is not None and ident.app_id not in self._cat:
            cat = self.cats.of(ident.app_id, ident.name)
            self.store.upsert_app(ident, cat)
            self._cat[ident.app_id] = self.store.apps().get(ident.app_id, {}).get("category_id") or cat
        self.focus, self.focus_normal, self.focus_known = ident, normal, True
        self.focus_title = None          # the title of the previous window must never label this one
        self.needs_snapshot = False
        self._apply("focus")

    def _tab_label(self):
        if not (self.track_tabs and self.focus and tabs.is_browser(self.focus.app_id)):
            return None
        return tabs.clean_title(self.focus_title, self.focus.app_id)

    def title_changed(self, title, seq=None, snapshot=False, source="kwin-title"):
        """Title (= active tab) of the focused window; only a browser's title is ever kept."""
        if not self._accept(source, seq, snapshot):
            return
        keep = self.focus is not None and tabs.is_browser(self.focus.app_id)
        self.focus_title = title if (keep and self.track_tabs) else None
        self._apply("tab")

    def set_track_tabs(self, on):
        if on == self.track_tabs:
            return
        self.track_tabs = on
        if not on:
            self.focus_title = None
        self._apply("tabs-setting")

    def idle_changed(self, idle):
        self.idle = idle
        self._apply("idle" if idle else "input")

    def set_idle_available(self, ok):
        self.idle_available = ok
        self._apply("idle-sensor")

    def lock_changed(self, locked):
        self.locked = locked
        if not locked:
            self.focus_known, self.needs_snapshot = False, True  # unlock needs fresh focus
        self._apply("lock" if locked else "unlock")

    def suspend_changed(self, suspended):
        self.suspended = suspended
        if not suspended:
            self.focus_known, self.needs_snapshot, self.idle = False, True, False
        self._apply("suspend" if suspended else "resume")

    def session_active_changed(self, active):
        self.session_active = active
        if active:
            self.focus_known, self.needs_snapshot = False, True
        self._apply("session-active" if active else "session-inactive")

    def display_changed(self, off):
        self.display_off = off
        self._apply("display-off" if off else "display-on")

    def pause_changed(self, paused):
        self.paused = paused
        self.store.set("paused", paused)
        self._apply("pause" if paused else "resume-pause")

    def set_exclusions(self, apps):
        self.exclusions = {a.lower() for a in apps}
        self._apply("exclusions")

    def set_kwin_connected(self, ok):
        if ok == self.kwin_connected:
            return
        self.kwin_connected = ok
        if not ok:
            self.focus_known = False
        self._apply("kwin-connected" if ok else "kwin-lost")
