"""Dashboard window (read-only view of the SQLite database; settings go through the collector)."""
import faulthandler
import json
import os
from datetime import date

from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtDBus import QDBusConnection, QDBusInterface
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QScrollArea, QSpinBox, QVBoxLayout,
                               QWidget)

from . import model, pc_model, power as P, power_model, prod_model, tabs, theme as T, uptime, usage
from .insights_pages import PcTimelinePage, ProductivityPage
from .power_page import AppPowerCard, PowerPage
from .categories import Categories
from .usage import fmt_duration
from .widgets import (Card, FlatButton, HourlyChart, PeriodPicker, Sidebar, Toggle, UptimeCard,
                      UsageSummary, UsageTable, font)

SERVICE, PATH, IFACE = "io.github.steptoweb7.ActivityMonitor.Collector", "/Collector", "io.github.steptoweb7.ActivityMonitor.Collector"


def stylesheet(t):
    return f"""
    QWidget {{ font-family: '{T.FONT_FAMILY}'; font-size: {T.SIZE_BODY}px; color: {t.text}; }}
    #root, #content, QScrollArea, #pagehost {{ background: {t.window}; border: none; }}
    #card {{ background: {t.card}; border: 1px solid {t.border}; border-radius: {T.RADIUS_CARD}px; }}
    #card QLabel {{ background: transparent; }}
    #title {{ font-size: {T.SIZE_TITLE}px; font-weight: 700; background: transparent; }}
    #metricSm {{ font-size: 28px; font-weight: 700; background: transparent; }}
    #metric {{ font-size: {T.SIZE_METRIC}px; font-weight: 700; background: transparent; }}
    #cardTitle {{ font-size: {T.SIZE_BODY}px; font-weight: 600; color: {t.muted}; background: transparent; }}
    #muted {{ color: {t.muted}; background: transparent; }}
    #note {{ color: {t.warn}; background: transparent; font-size: {T.SIZE_SMALL}px; }}
    #date {{ font-weight: 600; background: transparent; }}
    #h2 {{ font-size: 18px; font-weight: 600; background: transparent; }}
    #banner {{ background: {t.card}; border: 1px solid {t.border}; border-radius: 10px; }}
    QPushButton {{ background: {t.card}; border: 1px solid {t.border}; border-radius: 8px; padding: 0 12px; }}
    QPushButton:hover {{ background: {t.hover}; }}
    QPushButton:focus {{ border: 2px solid {t.accent}; }}
    QPushButton:disabled {{ color: {t.muted}; }}
    QPushButton[accent="true"] {{ color: #FFFFFF; background: {t.accent}; border: none; font-weight: 600; }}
    QPushButton[accent="true"]:disabled {{ background: {t.track}; color: {t.muted}; }}
    QPushButton[danger="true"] {{ color: {t.bad}; }}
    QLineEdit, QSpinBox, QDoubleSpinBox, QDateEdit, QComboBox, QListWidget {{ background: {t.card}; border: 1px solid {t.border};
        border-radius: 8px; padding: 4px 8px; min-height: 22px; selection-background-color: {t.accent}; }}
    QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus, QComboBox:focus {{ border: 2px solid {t.accent}; }}
    QComboBox QAbstractItemView {{ background: {t.card}; color: {t.text}; selection-background-color: {t.accent}; }}
    QListWidget::item {{ padding: 6px; }}
    QListWidget::item:selected {{ background: {t.select_bg}; color: {t.text}; }}
    QScrollBar:vertical {{ width: 10px; background: transparent; }}
    QScrollBar::handle:vertical {{ background: {t.border}; border-radius: 5px; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QToolTip {{ background: {t.card}; color: {t.text}; border: 1px solid {t.border}; padding: 6px; }}
    """


class CollectorClient:
    READ_TIMEOUT_MS = 2000      # the window must never wait long on a busy collector (default is 25 s)

    def __init__(self):
        self.iface = QDBusInterface(SERVICE, PATH, IFACE, QDBusConnection.sessionBus())
        self.iface.setTimeout(self.READ_TIMEOUT_MS)

    def status(self):
        if not self.iface.isValid():
            self.iface = QDBusInterface(SERVICE, PATH, IFACE, QDBusConnection.sessionBus())
            self.iface.setTimeout(self.READ_TIMEOUT_MS)
        if not self.iface.isValid():
            return None
        r = self.iface.call("Status").arguments()
        try:
            return json.loads(r[0]) if r else None
        except ValueError:
            return None

    def _invoke(self, name, args, slow):
        """Reads wait at most READ_TIMEOUT_MS; actions that really take time (reports, history) wait up to 25 s."""
        if slow:
            self.iface.setTimeout(25_000)
        try:
            return self.iface.call(name, *args)
        finally:
            if slow:
                self.iface.setTimeout(self.READ_TIMEOUT_MS)

    def call_str(self, name, *args, slow=False):
        """Slot that returns a string ('' = ok / nothing); None if the collector is unreachable."""
        if not self.iface.isValid():
            return None
        r = self._invoke(name, args, slow).arguments()
        return str(r[0]) if r else ""

    def call(self, name, *args):
        return self.iface.isValid() and self._invoke(name, args, True).type() != 3  # 3 = ErrorMessage


class Page(QWidget):
    def __init__(self):
        super().__init__()
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(T.SPACING[3])


class MainWindow(QWidget):
    def __init__(self, store, client=None):
        super().__init__()
        self.setObjectName("root")
        self.store, self.client, self.cats = store, client or CollectorClient(), Categories()
        self.setWindowTitle("Activity")
        self.resize(1100, 760)
        self.setMinimumSize(760, 520)
        self.tokens = T.LIGHT
        self.page_key, self.detail_app, self.selected_day = "overview", None, None
        self.status = None
        self.search = ""

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.sidebar = Sidebar()
        self.sidebar.navigate.connect(self.navigate)
        root.addWidget(self.sidebar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        host.setObjectName("pagehost")
        self.host_lay = QVBoxLayout(host)
        self.host_lay.setContentsMargins(T.PAD, T.PAD, T.PAD, T.PAD)
        self.host_lay.setSpacing(T.SPACING[3])
        scroll.setWidget(host)
        root.addWidget(scroll, 1)

        self.picker = PeriodPicker()
        self.picker.period_changed.connect(self._period_changed)
        self.picker.anchor_changed.connect(self._anchor_changed)
        self.host_lay.addWidget(self.picker)
        self.banner = QLabel()
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        self.banner.setContentsMargins(14, 10, 14, 10)
        self.host_lay.addWidget(self.banner)

        # detail header (back + app)
        self.detail_head = QWidget()
        dh = QHBoxLayout(self.detail_head)
        dh.setContentsMargins(0, 0, 0, 0)
        self.back = FlatButton("‹  Back")
        self.back.clicked.connect(self.close_detail)
        self.detail_title = QLabel()
        self.detail_title.setObjectName("h2")
        dh.addWidget(self.back)
        dh.addWidget(self.detail_title)
        dh.addStretch(1)
        self.host_lay.addWidget(self.detail_head)

        self.summary = UsageSummary()
        self.summary.day_selected.connect(self._bar_selected)
        self.uptime = UptimeCard()
        self.hourly = HourlyChart()
        self.app_power = AppPowerCard()
        self.tabs_card = UsageTable("Top 5 tabs", clickable=False)
        self.most = UsageTable("Most used")
        self.most.open_item.connect(self.open_detail)
        self.apps_table = UsageTable("Apps & websites")
        self.apps_table.open_item.connect(self.open_detail)
        self.cat_table = UsageTable("Categories", clickable=False)
        self.timeline_card = Card()
        self.timeline_title = QLabel("Timeline")
        self.timeline_title.setObjectName("cardTitle")
        self.timeline_list = QListWidget()
        self.timeline_list.setFocusPolicy(Qt.StrongFocus)
        self.timeline_list.setAccessibleName("Timeline of the selected day")
        self.timeline_card.lay.addWidget(self.timeline_title)
        self.timeline_card.lay.addWidget(self.timeline_list)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search apps")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setAccessibleName("Search apps")
        self.search_box.textChanged.connect(self._search)
        self.power_page = PowerPage()
        self.power_page.unit_changed.connect(lambda u: self.refresh())
        self.prod_page = ProductivityPage()
        self.prod_page.regenerate.connect(self._regen_prod_report)
        self.pc_page = PcTimelinePage()
        self.settings = self._build_settings()
        for w in (self.prod_page, self.pc_page, self.power_page, self.summary, self.uptime, self.hourly, self.tabs_card, self.app_power, self.most,
                  self.search_box, self.apps_table, self.cat_table, self.timeline_card, self.settings):
            self.host_lay.addWidget(w)
        self.host_lay.addStretch(1)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(5000)
        self._arm_watchdog()
        for seq, fn in ((QKeySequence("Ctrl+Left"), lambda: self.picker.step(-1)),
                        (QKeySequence("Ctrl+Right"), lambda: self.picker.step(1)),
                        (QKeySequence("Ctrl+T"), self.picker.go_today),
                        (QKeySequence("Ctrl+W"), self.close)):
            act = QAction(self)
            act.setShortcut(seq)
            act.triggered.connect(fn)
            self.addAction(act)
        self.apply_theme()
        self._layout_for_width()
        self.navigate("overview")

    # --- theme ---
    def apply_theme(self):
        pref = self.store.get("theme") or "system"
        dark = {"dark": True, "light": False}.get(pref)
        if dark is None:
            dark = QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        self.tokens = T.DARK if dark else T.LIGHT
        self.setStyleSheet(stylesheet(self.tokens))
        for w in (self.sidebar, self.summary.chart, self.hourly.chart, self.picker.seg, *self.findChildren(Toggle)):
            w.set_tokens(self.tokens)
        self.refresh()

    # --- navigation ---
    def navigate(self, key):
        self.page_key, self.detail_app, self.selected_day = key, None, None
        self.sidebar.current = key
        self.sidebar.update()
        self.refresh()

    def open_detail(self, app):
        self.detail_app, self.selected_day = app, None
        self.refresh()

    def close_detail(self):
        self.detail_app, self.selected_day = None, None
        self.refresh()

    def _period_changed(self, _):
        self.selected_day = None
        self.refresh()

    def _anchor_changed(self, _):
        self.selected_day = None
        self.refresh()

    def _bar_selected(self, key):
        if self.picker.period == "day" and key is not None:
            self.picker.set_anchor(key, emit=False)
            self.selected_day = None
        else:
            self.selected_day = key
        self.refresh()

    def _search(self, text):
        self.search = text
        self.refresh()

    # --- responsive ---
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout_for_width()

    def _layout_for_width(self):
        self.sidebar.setVisible(self.width() >= 900)  # collapse below 900 px

    # --- data ---
    def refresh(self):
        key, period = self.page_key, self.picker.period
        detail = self.detail_app
        is_settings = key == "settings"
        is_power = key == "power"
        show_period = not is_settings
        for w in (self.picker.seg, self.picker.prev, self.picker.label, self.picker.next, self.picker.today):
            w.setVisible(show_period)
        self.picker.title.setText({"settings": "Settings", "power": "Power Usage", "productivity": "Productivity Insights",
                                   "pc": "PC Activity Timeline"}.get(key, "Screen Time"))
        self._poll_status()
        for pg in (self.power_page, self.prod_page, self.pc_page):
            pg.setVisible(False)
        if is_power:
            self._refresh_power()
            return
        if key in ("productivity", "pc"):
            self._refresh_insight(key)
            return
        v = model.build(self.store, period, self.picker.anchor, app_filter=detail,
                        selected_day=self.selected_day, search=self.search if key == "apps" else "")
        apps = self.store.apps()
        icons = {k: a["icon"] for k, a in apps.items()}
        self.detail_head.setVisible(bool(detail))
        if detail:
            self.detail_title.setText(apps.get(detail, {}).get("name", detail))

        on_overview = key == "overview" or bool(detail)
        self.summary.setVisible(on_overview)
        self.uptime.setVisible(key == "overview" and not detail)
        self.hourly.setVisible(on_overview and bool(v.hour_bars))
        self.most.setVisible(key == "overview" and not detail)
        self.app_power.setVisible(bool(detail))
        self.tabs_card.setVisible(bool(detail) and tabs.is_browser(detail))
        self.search_box.setVisible(key == "apps" and not detail)
        self.apps_table.setVisible(key == "apps" and not detail)
        self.cat_table.setVisible(key == "categories" and not detail)
        self.timeline_card.setVisible(key == "timeline" and not detail)
        self.settings.setVisible(is_settings)

        t = self.tokens
        if on_overview:
            self.summary.show_view(v, t, self.selected_day)
            if v.hour_bars:
                self.hourly.show_view(v, t)
        if key == "overview" and not detail:
            self.uptime.show_view(uptime.build(self.store, period, self.picker.anchor), t,
                                  lambda: uptime.current_ms(self.store))
        if detail:
            self._fill_app_power(detail, v)
            if tabs.is_browser(detail):
                self._fill_tabs(detail, v)
        sel = f" — {v.selected_day.strftime('%A, %B %-d')}" if (v.selected_day and period != "day") else ""
        if key == "overview" and not detail:
            self.most.title_label.setText("Most used" + sel)
            self.most.set_rows(v.rows, t, icons, "No activity recorded", limit=4)
        if key == "apps" and not detail:
            self.apps_table.title_label.setText("All apps" + sel)
            self.apps_table.set_rows(v.rows, t, icons, "No apps match" if self.search else "No activity recorded")
        if key == "categories" and not detail:
            self.cat_table.set_rows(v.categories, t, {}, "No activity recorded")
            self.cat_table.canvas.update()
        if key == "timeline" and not detail:
            self._fill_timeline()
        self._banner(v)
        if is_settings:
            self._sync_settings()

    def _arm_watchdog(self):
        """If the window's event loop is blocked for 8 s, the Python stack of every thread is written to
        freeze.log in the data folder (local only), so a 'not responding' freeze can be traced to its cause."""
        try:
            from .store import data_dir
            self._wd_file = open(os.path.join(data_dir(), "freeze.log"), "a")
        except OSError:
            return
        self._wd_timer = QTimer(self)
        self._wd_timer.timeout.connect(lambda: faulthandler.dump_traceback_later(8, file=self._wd_file))
        self._wd_timer.start(1000)

    def _fill_tabs(self, app, v):
        """Top 5 tabs of a browser for the period (or the selected day). Real data only, never guessed."""
        a_ms, b_ms = usage.range_ms(*((v.selected_day,) * 2 if v.selected_day else (v.first, v.last)))
        tv = tabs.top_tabs(self.store, app, a_ms, b_ms, site_fn=tabs.site_for_title)
        rows = list(tv.rows)
        if tv.other_ms:
            rows.append(model.Row("", "Other tabs", tv.other_ms, usage.share(tv.other_ms, tv.total_ms), "other", []))
        if tv.unlabelled_ms and rows:
            rows.append(model.Row("", "Tab not recorded", tv.unlabelled_ms, usage.share(tv.unlabelled_ms, tv.total_ms),
                                  "other", []))
        on = bool(self.store.get("track_browser_tabs"))
        self.tabs_card.set_rows(rows, self.tokens, {},
                                "No tab data for this period yet." if on else
                                "Turn on Browser tabs in Settings to see which tabs you use.")

    def _fill_app_power(self, app, v):
        """Power block of an app's detail view: same period as the screen-time numbers above it."""
        a_ms, b_ms = usage.range_ms(v.first, v.last)
        live = None
        if v.first <= date.today() <= v.last:
            try:
                live = json.loads(self.client.call_str("PowerLiveApps") or "null")
            except ValueError:
                live = None
        label = {"day": "Day", "week": "Week", "month": "Month"}[self.picker.period]
        self.app_power.show_app(self.store, app, a_ms, b_ms, self.store.apps(), live, label)

    def _refresh_insight(self, key):
        """Productivity Insights / PC Activity Timeline: hide every screen-time card, reuse picker, cards and tokens."""
        for w in (self.summary, self.uptime, self.hourly, self.most, self.search_box, self.apps_table, self.cat_table,
                  self.timeline_card, self.settings, self.detail_head, self.app_power, self.tabs_card):
            w.setVisible(False)
        msgs = []
        if self.status is None:
            msgs.append("The collector is not running, so new activity and power events are not being recorded.")
        if key == "productivity":
            v = prod_model.build(self.store, self.picker.period, self.picker.anchor)
            self.prod_page.setVisible(True)
            self.prod_page.show_view(v, self.tokens, self.store)
            if self.status is not None and self.status.get("paused"):
                msgs.append("Tracking is paused. Activity is not being recorded.")
        else:
            v = pc_model.build(self.store, self.picker.period, self.picker.anchor)
            self.pc_page.setVisible(True)
            self.pc_page.show_view(v, self.tokens)
        self.banner.setText("\n".join(msgs))
        self.banner.setVisible(bool(msgs))

    def _regen_prod_report(self):
        from datetime import timedelta
        today = date.today()
        monday = today - timedelta(days=today.weekday()) - timedelta(days=7)
        path = self.client.call_str("ProdGenerateReport", monday.isoformat(), slow=True)
        QTimer.singleShot(300, self.refresh)
        if path:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _refresh_power(self):
        """Power Usage page: hides every screen-time card; same picker, cards, charts and tokens."""
        for w in (self.summary, self.uptime, self.hourly, self.most, self.search_box, self.apps_table, self.cat_table,
                  self.timeline_card, self.settings, self.detail_head, self.app_power, self.tabs_card):
            w.setVisible(False)
        self.power_page.setVisible(True)
        g = self.store.get
        unit = self.power_page.unit.current
        v = power_model.build(self.store, self.picker.period, self.picker.anchor, unit,
                              calibration=float(g("power_calibration") or 1.0),
                              interval_s=int(g("power_interval_s") or 5))
        st = self.status or {}
        diag = self._power_diag()
        src = diag.get("source")
        label = (src["model"] + " (PSU, PC only)") if src and src["kind"] == "psu_hwmon" else (src["model"] if src else "no source")
        self.power_page.show_view(v, self.tokens, self.store, unit, label)
        a_ms, b_ms = usage.range_ms(v.first, v.last)
        live = None
        try:
            live = json.loads(self.client.call_str("PowerLiveApps") or "null")
        except ValueError:
            live = None
        today = date.today()
        cur = v.first <= today <= v.last
        when = {"day": "Today", "week": "This Week", "month": "This Month"}[v.period] if cur else "Selected"
        top = power_model.top_apps(self.store, a_ms, b_ms, self.store.apps(), live if cur else None)
        self.power_page.show_top(top, self.tokens, when)
        msgs = []
        if not g("power_enabled") or g("power_source") == "off":
            msgs.append("Power monitoring is switched off in Settings.")
        elif src is None:
            msgs.append("Power: unavailable. " + " ".join(diag.get("notes", [])))
        elif (st.get("power") or {}).get("error"):
            msgs.append("Power sensor problem: " + st["power"]["error"] + ". Missing readings are gaps, not zero.")
        if self.status is None:
            msgs.append("The collector is not running, so power is not being recorded.")
        self.banner.setText("\n".join(msgs))
        self.banner.setVisible(bool(msgs))

    def _power_diag(self):
        r = self.client.call_str("PowerDiagnostics")
        try:
            return json.loads(r) if r else {}
        except ValueError:
            return {}

    def _fill_timeline(self):
        day = self.selected_day or (self.picker.anchor if self.picker.period == "day" else self.picker.anchor)
        segs = model.timeline(self.store, day)
        self.timeline_title.setText("Timeline — " + day.strftime("%A, %B %-d"))
        self.timeline_list.clear()
        from datetime import datetime
        for s in segs[-400:][::-1]:
            a = datetime.fromtimestamp(s.start / 1000).strftime("%H:%M")
            b = datetime.fromtimestamp(s.end / 1000).strftime("%H:%M")
            self.timeline_list.addItem(f"{a}–{b}    {s.name}    {fmt_duration(s.ms)}")
        if not segs:
            self.timeline_list.addItem("No activity recorded")

    def _poll_status(self):
        st = self.client.status()
        self.status = st
        if st is None:
            self.sidebar.set_status("Collector not running", "bad")
        elif st["paused"]:
            self.sidebar.set_status("Tracking paused", "warn")
        elif not st["kwin"]:
            self.sidebar.set_status("Window sensor unavailable", "bad")
        elif st["state"] == "ACTIVE":
            self.sidebar.set_status("Tracking active", "good")
        elif st["state"] == "IDLE":
            self.sidebar.set_status("Idle", "muted")
        elif st["state"] in ("LOCKED", "SUSPENDED", "INACTIVE_SESSION", "DISPLAY_OFF"):
            self.sidebar.set_status("Not counting: " + st["state"].replace("_", " ").lower(), "muted")
        else:
            self.sidebar.set_status("Waiting for focus…" if st["state"] == "UNKNOWN" else "Tracking active", "muted")

    def _banner(self, v):
        st, msgs = self.status, []
        if st is None:
            msgs.append("The collector is not running, so new activity is not being recorded. "
                        "Start it with: systemctl --user start activity-monitor-collector")
        else:
            if st["paused"]:
                msgs.append("Tracking is paused. Activity is not being recorded.")
            if not st["kwin"]:
                msgs.append({
                    "kwin": "The window sensor (KWin script) is not connected: activity is unknown, not zero.",
                    "gnome-extension": "Waiting for the GNOME Shell extension. Enable it with: "
                                       "gnome-extensions enable activity-monitor@steptoweb7.github.io "
                                       "(log out and back in if it is not listed yet).",
                    "x11": "The X11 window sensor is not connected: activity is unknown, not zero.",
                }.get(st.get("focus_backend"), "No supported window sensor for this desktop: window activity is N/A "
                                               "(built for KDE Plasma, GNOME and X11 sessions)."))
            if not st["idle"]:
                msgs.append("Idle detection is unavailable (N/A) on this desktop, so time while you are away may be counted.")
        if v.first_data and self.picker.anchor < v.first_data and not v.has_data and self.picker.period == "day":
            msgs.append("No data: tracking had not started yet on this day.")
        self.banner.setText("\n".join(msgs))
        self.banner.setVisible(bool(msgs))

    # --- settings page ---
    def _build_settings(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(T.SPACING[3])

        def row(label, control, hint=""):
            line = QHBoxLayout()
            col = QVBoxLayout()
            col.setSpacing(2)
            l1 = QLabel(label)
            l1.setStyleSheet("font-weight: 600; background: transparent;")
            col.addWidget(l1)
            if hint:
                h = QLabel(hint)
                h.setObjectName("muted")
                h.setWordWrap(True)
                col.addWidget(h)
            line.addLayout(col, 1)
            line.addWidget(control)
            return line

        gen, trk, data = Card(), Card(), Card()
        self.theme_box = QComboBox()
        self.theme_box.addItems(["System", "Light", "Dark"])
        self.theme_box.setAccessibleName("Theme")
        self.theme_box.activated.connect(lambda i: self._set("theme", ["system", "light", "dark"][i]))
        gen.lay.addLayout(row("Theme", self.theme_box, "System follows your desktop colour scheme."))

        self.pause_toggle = Toggle(False, "Pause tracking")
        self.pause_toggle.toggled.connect(lambda on: (self.client.call("SetPaused", on), self.refresh()))
        trk.lay.addLayout(row("Pause tracking", self.pause_toggle, "While paused nothing is recorded."))
        self.idle_spin = QSpinBox()
        self.idle_spin.setRange(1, 60)
        self.idle_spin.setSuffix(" min")
        self.idle_spin.setAccessibleName("Idle threshold in minutes")
        self.idle_spin.editingFinished.connect(lambda: self._set("idle_threshold_s", self.idle_spin.value() * 60))
        trk.lay.addLayout(row("Idle threshold", self.idle_spin,
                              "Time counts until your last input plus this threshold. Reading without touching "
                              "the keyboard or mouse for longer may be undercounted."))
        self.tabs_toggle = Toggle(False, "Browser tabs")
        self.tabs_toggle.toggled.connect(lambda on: self._set("track_browser_tabs", on))
        trk.lay.addLayout(row("Browser tabs", self.tabs_toggle,
                              "Shows your most used tabs inside a browser. Stores the title of the active tab next to "
                              "the browser's time (KDE only). Titles can contain personal information; they stay on "
                              "this computer. Off by default."))
        self.excl_list = QListWidget()
        self.excl_list.setMaximumHeight(96)
        self.excl_list.setAccessibleName("Excluded apps")
        self.excl_edit = QLineEdit()
        self.excl_edit.setPlaceholderText("App id, e.g. org.kde.konsole")
        self.excl_edit.setAccessibleName("App to exclude")
        add, rem = FlatButton("Add"), FlatButton("Remove")
        add.clicked.connect(self._excl_add)
        self.excl_edit.returnPressed.connect(self._excl_add)
        rem.clicked.connect(self._excl_remove)
        trk.lay.addWidget(self._label("Exclusions", "Excluded time is not recorded and not redistributed."))
        trk.lay.addWidget(self.excl_list)
        er = QHBoxLayout()
        for x in (self.excl_edit, add, rem):
            er.addWidget(x, 1 if x is self.excl_edit else 0)
        trk.lay.addLayout(er)

        self.retention_box = QComboBox()
        self.retention_opts = [("Keep forever", 0), ("90 days", 90), ("1 year", 365)]
        self.retention_box.addItems([n for n, _ in self.retention_opts])
        self.retention_box.setAccessibleName("Retention")
        self.retention_box.activated.connect(lambda i: self._set("retention_days", self.retention_opts[i][1]))
        data.lay.addLayout(row("Retention", self.retention_box, "Older activity is deleted automatically."))
        exp = FlatButton("Export CSV…")
        exp.clicked.connect(self._export)
        data.lay.addLayout(row("Export", exp, "Raw intervals; totals match the dashboard."))
        dele = FlatButton("Delete history…")
        dele.setProperty("danger", True)
        dele.clicked.connect(self._delete)
        data.lay.addLayout(row("Delete history", dele, "Removes all recorded activity. This cannot be undone."))
        self.settings_note = QLabel("All data stays on this computer. No account, no cloud, no telemetry.")
        self.settings_note.setObjectName("muted")
        pw = self._build_power_settings(row)
        pr = self._build_prod_settings(row)
        for c in (gen, trk, pr, pw, data):
            lay.addWidget(c)
        lay.addWidget(self.settings_note)
        return w

    def _build_prod_settings(self, row):
        pr = Card()
        h = QLabel("Productivity")
        h.setObjectName("cardTitle")
        pr.lay.addWidget(h)
        pr.lay.addWidget(self._label("Category classes",
                                     "Each category counts as productive, neutral or distracting. "
                                     "Score = 100 × (productive + ½ × neutral) ÷ tracked active time."))
        self.prod_class_boxes = {}
        labels = [(pm_k, pm_v) for pm_k, pm_v in prod_model.CLASS_LABEL.items()]
        for cid in Categories.ids():
            box = QComboBox()
            box.addItems([v for _k, v in labels])
            box.setAccessibleName(f"Class of {Categories.name(cid)}")
            box.activated.connect(lambda i, cid=cid: self._set_prod_class(cid, labels[i][0]))
            self.prod_class_boxes[cid] = box
            pr.lay.addLayout(row(Categories.name(cid), box))
        self.prod_goal_p = QSpinBox()
        self.prod_goal_p.setRange(0, 1440)
        self.prod_goal_p.setSuffix(" min")
        self.prod_goal_p.setAccessibleName("Daily productive goal in minutes")
        self.prod_goal_p.editingFinished.connect(lambda: self._set("prod_goal_productive_min", self.prod_goal_p.value()))
        pr.lay.addLayout(row("Daily goal: productive time", self.prod_goal_p, "At least this much per day. 0 turns the goal off."))
        self.prod_goal_d = QSpinBox()
        self.prod_goal_d.setRange(0, 1440)
        self.prod_goal_d.setSuffix(" min")
        self.prod_goal_d.setAccessibleName("Daily distracting limit in minutes")
        self.prod_goal_d.editingFinished.connect(lambda: self._set("prod_goal_distracting_min", self.prod_goal_d.value()))
        pr.lay.addLayout(row("Daily limit: distracting time", self.prod_goal_d, "At most this much per day. 0 turns the limit off."))
        self.prod_reports = Toggle(True, "Weekly productivity report")
        self.prod_reports.toggled.connect(lambda on: self._set("prod_reports", on))
        pr.lay.addLayout(row("Weekly report", self.prod_reports, "Created after local Monday 00:00 for the previous week, "
                                                                  "or at next start if the PC was off."))
        self.prod_notify = Toggle(True, "Productivity report notification")
        self.prod_notify.toggled.connect(lambda on: self._set("prod_notify", on))
        pr.lay.addLayout(row("Notify when ready", self.prod_notify))
        return pr

    def _set_prod_class(self, cid, cls):
        cur = prod_model.class_map(self.store)
        cur[cid] = cls
        self._set("prod_classes", cur)

    def _build_power_settings(self, row):
        pw = Card()
        h = QLabel("Power Usage & Cost")
        h.setObjectName("cardTitle")
        pw.lay.addWidget(h)
        self.pw_enabled = Toggle(True, "Monitor power")
        self.pw_enabled.toggled.connect(lambda on: self._set("power_enabled", on))
        pw.lay.addLayout(row("Monitor power", self.pw_enabled,
                             "Records PC power independently of app tracking. Never sums CPU/GPU readings into the total."))
        self.pw_source = QComboBox()
        self.pw_source_opts = [("Automatic", "auto"), ("PSU sensor (hwmon)", "psu"), ("Off", "off")]
        self.pw_source.addItems([n for n, _ in self.pw_source_opts])
        self.pw_source.setAccessibleName("Power source")
        self.pw_source.activated.connect(lambda i: self._set("power_source", self.pw_source_opts[i][1]))
        pw.lay.addLayout(row("Source", self.pw_source, "Priority: AC smart plug (not supported yet), then the PSU hwmon sensor."))
        self.pw_diag = QLabel("")
        self.pw_diag.setObjectName("muted")
        self.pw_diag.setWordWrap(True)
        self.pw_diag.setTextInteractionFlags(Qt.TextSelectableByMouse)
        pw.lay.addWidget(self.pw_diag)
        self.pw_interval = QSpinBox()
        self.pw_interval.setRange(1, 30)
        self.pw_interval.setSuffix(" s")
        self.pw_interval.setAccessibleName("Sample interval in seconds")
        self.pw_interval.editingFinished.connect(lambda: self._set("power_interval_s", self.pw_interval.value()))
        pw.lay.addLayout(row("Sample interval", self.pw_interval, "1–30 seconds."))
        self.pw_cal = QDoubleSpinBox()
        self.pw_cal.setRange(0.5, 1.5)
        self.pw_cal.setSingleStep(0.01)
        self.pw_cal.setDecimals(3)
        self.pw_cal.setAccessibleName("Calibration factor")
        self.pw_cal.editingFinished.connect(lambda: self._set("power_calibration", round(self.pw_cal.value(), 4)))
        pw.lay.addLayout(row("Calibration", self.pw_cal,
                             "Multiplier applied to estimated AC power. Compare with a wall meter and adjust; "
                             "PSU efficiency is a laboratory reference curve, not measured for your unit."))
        self.currency_edit = QLineEdit()
        self.currency_edit.setMaxLength(6)
        self.currency_edit.setFixedWidth(90)
        self.currency_edit.setPlaceholderText("e.g. EUR")
        self.currency_edit.setAccessibleName("Currency code")
        self.currency_edit.editingFinished.connect(
            lambda: self._set("currency", self.currency_edit.text().strip().upper() or "USD"))
        pw.lay.addLayout(row("Currency", self.currency_edit, "Any code you like (EUR, USD, GBP, RON…). It only labels "
                                                              "prices: enter tariffs in this currency."))
        pw.lay.addWidget(self._label("Electricity tariff (price per kWh)",
                                     "Enter the final price from your electricity bill. Tariffs you mark as "
                                     "unconfirmed are labelled as such."))
        self.tariff_list = QListWidget()
        self.tariff_list.setMaximumHeight(96)
        self.tariff_list.setAccessibleName("Tariff history")
        pw.lay.addWidget(self.tariff_list)
        tr = QHBoxLayout()
        self.t_price = QLineEdit()
        self.t_price.setPlaceholderText("Price per kWh")
        self.t_price.setAccessibleName("Price per kWh")
        self.t_from = QDateEdit(QDate.currentDate())
        self.t_from.setCalendarPopup(True)
        self.t_from.setAccessibleName("Valid from")
        self.t_from.setMinimumWidth(130)
        self.pw_cal.setMinimumWidth(90)
        self.t_vat = QCheckBox("VAT incl.")
        self.t_vat.setChecked(True)
        self.t_conf = QCheckBox("Confirmed")
        add = FlatButton("Add tariff", True)
        add.clicked.connect(self._tariff_add)
        for x in (self.t_price, self.t_from, self.t_vat, self.t_conf, add):
            tr.addWidget(x, 1 if x is self.t_price else 0)
        pw.lay.addLayout(tr)
        tb = QHBoxLayout()
        rem = FlatButton("Delete selected")
        rem.clicked.connect(self._tariff_delete)
        rc = FlatButton("Recalculate costs…")
        rc.clicked.connect(self._recalc)
        for x in (rem, rc):
            tb.addWidget(x)
        tb.addStretch(1)
        pw.lay.addLayout(tb)
        self.pw_reports = Toggle(True, "Weekly power report")
        self.pw_reports.toggled.connect(lambda on: self._set("power_reports", on))
        pw.lay.addLayout(row("Weekly report", self.pw_reports, "Created after local Monday 00:00 for the previous week, "
                                                                "or at next start if the PC was off."))
        self.pw_notify = Toggle(True, "Report notification")
        self.pw_notify.toggled.connect(lambda on: self._set("power_notify", on))
        pw.lay.addLayout(row("Notify when ready", self.pw_notify))
        regen = FlatButton("Regenerate last week")
        regen.clicked.connect(self._regen_report)
        pw.lay.addLayout(row("Regenerate report", regen, "Adds a new revision after you correct tariffs."))
        ex = FlatButton("Export power CSV…")
        ex.clicked.connect(self._export_power)
        pw.lay.addLayout(row("Export power data", ex, "Hourly energy, cost, source and quality."))
        return pw

    def _tariff_add(self):
        from datetime import datetime as dt
        price = self.t_price.text().strip().replace(",", ".")
        d = self.t_from.date()
        frm = int(dt(d.year(), d.month(), d.day()).astimezone().timestamp() * 1000)
        err = self.client.call_str("PowerAddTariff", json.dumps({
            "valid_from_ms": frm, "valid_to_ms": None, "price_per_kwh": price, "vat_included": int(self.t_vat.isChecked()),
            "confirmed": int(self.t_conf.isChecked()), "source": "user"}), slow=True)
        if err is None:
            err = "The collector is not running."
        if err:
            QMessageBox.warning(self, "Tariff", err)
        else:
            self.t_price.clear()
        QTimer.singleShot(200, self.refresh)

    def _tariff_delete(self):
        item = self.tariff_list.currentItem()
        if item and item.data(Qt.UserRole):
            self.client.call("PowerDeleteTariff", int(item.data(Qt.UserRole)))
            QTimer.singleShot(200, self.refresh)

    def _recalc(self):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("Recalculate costs")
        box.setText("Recalculate all stored costs with the current tariff history?")
        box.setInformativeText("Past costs are normally frozen. This overwrites them.")
        box.setStandardButtons(QMessageBox.Cancel | QMessageBox.Yes)
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec() == QMessageBox.Yes:
            self.client.call("PowerRecalculateCosts")
            QTimer.singleShot(500, self.refresh)

    def _regen_report(self):
        from datetime import date, timedelta
        today = date.today()
        monday = today - timedelta(days=today.weekday()) - timedelta(days=7)
        path = self.client.call_str("PowerGenerateReport", monday.isoformat(), slow=True)
        QTimer.singleShot(300, self.refresh)
        if path:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _export_power(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export power CSV", os.path.expanduser("~/power.csv"), "CSV (*.csv)")
        if path:
            power_model.export_csv(self.store, path)

    def _label(self, title, hint):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        a = QLabel(title)
        a.setStyleSheet("font-weight: 600; background: transparent;")
        b = QLabel(hint)
        b.setObjectName("muted")
        b.setWordWrap(True)
        v.addWidget(a)
        v.addWidget(b)
        return box

    def _set(self, key, value):
        ok = self.client.call("SetSetting", key, json.dumps(value))
        if not ok:
            QMessageBox.warning(self, "Collector not running", "The setting could not be saved because the "
                                "collector is not running.")
        QTimer.singleShot(150, self.apply_theme if key == "theme" else self.refresh)

    def _sync_settings(self):
        g = self.store.get
        self.theme_box.setCurrentIndex({"system": 0, "light": 1, "dark": 2}.get(g("theme") or "system", 0))
        self.idle_spin.blockSignals(True)
        self.idle_spin.setValue(int(g("idle_threshold_s")) // 60)
        self.idle_spin.blockSignals(False)
        self.pause_toggle.set_on(bool(g("paused")))
        days = g("retention_days") or 0
        self.retention_box.setCurrentIndex(next((i for i, (_, d) in enumerate(self.retention_opts) if d == days), 0))
        self.tabs_toggle.set_on(bool(g("track_browser_tabs")))
        self.excl_list.clear()
        self.excl_list.addItems(sorted(g("exclusions") or []))
        cm = prod_model.class_map(self.store)
        keys = list(prod_model.CLASS_LABEL)
        for cid, box in self.prod_class_boxes.items():
            box.setCurrentIndex(keys.index(cm.get(cid, "neutral")))
        for sp, key in ((self.prod_goal_p, "prod_goal_productive_min"), (self.prod_goal_d, "prod_goal_distracting_min")):
            sp.blockSignals(True)
            sp.setValue(int(g(key) or 0))
            sp.blockSignals(False)
        self.prod_reports.set_on(bool(g("prod_reports")))
        self.prod_notify.set_on(bool(g("prod_notify")))
        self.currency_edit.setText(str(g("currency") or "USD"))
        self.pw_enabled.set_on(bool(g("power_enabled")))
        self.pw_source.setCurrentIndex(next((i for i, (_, k) in enumerate(self.pw_source_opts) if k == g("power_source")), 0))
        self.pw_interval.blockSignals(True)
        self.pw_interval.setValue(int(g("power_interval_s") or 5))
        self.pw_interval.blockSignals(False)
        self.pw_cal.blockSignals(True)
        self.pw_cal.setValue(float(g("power_calibration") or 1.0))
        self.pw_cal.blockSignals(False)
        self.pw_reports.set_on(bool(g("power_reports")))
        self.pw_notify.set_on(bool(g("power_notify")))
        diag = self._power_diag()
        src = diag.get("source")
        self.pw_diag.setText("Diagnostics: " + (f"{src['model']} · scope {src['scope']} · "
                             + ("AC" if src["ac"] else "DC output, estimated to AC") + " · " + " · ".join(src["lines"])
                             if src else " ".join(diag.get("notes", ["collector not running"]))))
        self.tariff_list.clear()
        _cur, allt = power_model.current_tariff(self.store, 0)
        from datetime import datetime as dt
        cur = (g("currency") or "USD").upper()
        for t in sorted(allt, key=lambda t: t["valid_from_ms"]):
            it = QListWidgetItem(f"{dt.fromtimestamp(t['valid_from_ms'] / 1000):%Y-%m-%d} →  {P.money(t['price_per_kwh'])} {cur}/kWh ({t['price_per_kwh']})"
                                 f" · {'VAT incl.' if t['vat_included'] else 'excl. VAT'} · "
                                 f"{'confirmed' if t['confirmed'] else 'unconfirmed'}")
            it.setData(Qt.UserRole, t["id"])
            self.tariff_list.addItem(it)

    def _excl_add(self):
        name = self.excl_edit.text().strip()
        if name:
            cur = set(self.store.get("exclusions") or [])
            cur.add(name)
            self._set("exclusions", sorted(cur))
            self.excl_edit.clear()

    def _excl_remove(self):
        item = self.excl_list.currentItem()
        if item:
            cur = set(self.store.get("exclusions") or [])
            cur.discard(item.text())
            self._set("exclusions", sorted(cur))

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", os.path.expanduser("~/activity-monitor.csv"), "CSV (*.csv)")
        if path:
            self.store.export_csv(path)

    def _delete(self):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Delete history")
        box.setText("Delete all recorded activity?")
        box.setInformativeText("This cannot be undone.")
        box.setStandardButtons(QMessageBox.Cancel | QMessageBox.Yes)
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec() == QMessageBox.Yes:
            self.client.call("DeleteHistory")
            QTimer.singleShot(300, self.refresh)
