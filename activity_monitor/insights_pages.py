"""Productivity Insights and PC Activity Timeline pages: same Card/BarChart/tooltip/tokens as the rest of the dashboard."""
import os
from datetime import datetime
from html import escape

from PySide6.QtCore import QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont, QPainter, QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QToolTip, QVBoxLayout, QWidget

from . import pc_model as PC
from . import prod_model as PM
from . import prod_report
from . import theme as T
from . import usage
from .categories import Categories
from .power_page import Metric, ShareBar
from .usage import fmt_duration
from .widgets import BarChart, Card, FlatButton, font


def _tok(dark):
    return T.DARK if dark else T.LIGHT


def class_color(cls, dark):
    t = _tok(dark)
    return {"productive": t.good, "neutral": t.muted, "distracting": t.bad}.get(cls, t.muted)


def state_color(state, dark):
    t = _tok(dark)
    return {"active": t.good, "idle": t.warn, "locked": t.accent, "sleep": t.muted, "on": t.border,
            "off": t.track}.get(state, t.track)


def _legend(items, dark):
    return "&nbsp;&nbsp;".join(f'<span style="color:{c}; font-weight:700;">&#9644;</span> {escape(n)}' for n, c in items)


def _clear(layout):
    while layout.count():
        w = layout.takeAt(0).widget()
        if w:
            w.setParent(None)
            w.deleteLater()


class ProductivityPage(QWidget):
    regenerate = Signal()

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(T.SPACING[3])

        self.metrics = Card()
        row = QHBoxLayout()
        row.setSpacing(T.SPACING[4])
        self.m_score, self.m_prod = Metric("Productivity Score"), Metric("Productive")
        self.m_neutral, self.m_dist = Metric("Neutral"), Metric("Distracting")
        for m in (self.m_score, self.m_prod, self.m_neutral, self.m_dist):
            row.addWidget(m, 1)
        self.metrics.lay.addLayout(row)
        self.note = QLabel("")
        self.note.setObjectName("note")
        self.note.setWordWrap(True)
        self.metrics.lay.addWidget(self.note)
        lay.addWidget(self.metrics)

        self.cat_card = Card()
        t = QLabel("Where the time went")
        t.setObjectName("cardTitle")
        self.cat_card.lay.addWidget(t)
        self.cat_grid = QGridLayout()
        self.cat_grid.setHorizontalSpacing(T.SPACING[3])
        self.cat_grid.setVerticalSpacing(T.SPACING[2])
        self.cat_grid.setColumnStretch(0, 1)
        for c, wd in ((1, 100), (2, 70), (3, 110)):
            self.cat_grid.setColumnMinimumWidth(c, wd)
        self.cat_card.lay.addLayout(self.cat_grid)
        lay.addWidget(self.cat_card)

        self.chart_card = Card()
        self.chart_title = QLabel("Productivity by day")
        self.chart_title.setObjectName("cardTitle")
        self.chart = BarChart(height=150, selectable=False)
        self._style_chart(self.chart)
        self.chart_legend = QLabel("")
        self.chart_legend.setObjectName("muted")
        self.chart_legend.setTextFormat(Qt.RichText)
        self.chart_legend.setWordWrap(True)
        for w in (self.chart_title, self.chart, self.chart_legend):
            self.chart_card.lay.addWidget(w)
        lay.addWidget(self.chart_card)

        self.hours_card = Card()
        self.hours_title = QLabel("Most productive hours")
        self.hours_title.setObjectName("cardTitle")
        self.hours = BarChart(height=130, axis_every=3, selectable=False)
        self._style_chart(self.hours)
        self.hours_text = QLabel("")
        self.hours_text.setObjectName("muted")
        self.hours_text.setWordWrap(True)
        for w in (self.hours_title, self.hours, self.hours_text):
            self.hours_card.lay.addWidget(w)
        lay.addWidget(self.hours_card)

        self.goal_card = Card()
        t = QLabel("Daily goals")
        t.setObjectName("cardTitle")
        self.goal_card.lay.addWidget(t)
        self.goal_grid = QGridLayout()
        self.goal_grid.setVerticalSpacing(T.SPACING[1])
        self.goal_card.lay.addLayout(self.goal_grid)
        self.goal_hint = QLabel("Goals are set in Settings → Productivity.")
        self.goal_hint.setObjectName("muted")
        self.goal_card.lay.addWidget(self.goal_hint)
        lay.addWidget(self.goal_card)

        self.cmp_card = Card()
        t = QLabel("Compared with previous period")
        t.setObjectName("cardTitle")
        self.cmp_text = QLabel("")
        self.cmp_text.setWordWrap(True)
        self.cmp_note = QLabel("")
        self.cmp_note.setObjectName("muted")
        self.cmp_note.setWordWrap(True)
        for w in (t, self.cmp_text, self.cmp_note):
            self.cmp_card.lay.addWidget(w)
        lay.addWidget(self.cmp_card)

        self.rep_card = Card()
        rh = QHBoxLayout()
        t = QLabel("Weekly reports")
        t.setObjectName("cardTitle")
        rh.addWidget(t)
        rh.addStretch(1)
        regen = FlatButton("Regenerate last week")
        regen.clicked.connect(self.regenerate)
        rh.addWidget(regen)
        self.rep_card.lay.addLayout(rh)
        self.rep_box = QVBoxLayout()
        self.rep_box.setSpacing(T.SPACING[1])
        self.rep_card.lay.addLayout(self.rep_box)
        lay.addWidget(self.rep_card)

    @staticmethod
    def _style_chart(ch):
        ch.color_fn = class_color
        ch.name_fn = lambda k: PM.CLASS_LABEL.get(k, k)
        ch.value_fn = fmt_duration

    def show_view(self, v, tokens, store):
        d = tokens.dark
        for ch in (self.chart, self.hours):
            ch.set_tokens(tokens)
        f = fmt_duration
        if v.has_data:
            self.m_score.set("—" if v.score is None else str(v.score), "out of 100")
            for m, k in ((self.m_prod, "productive"), (self.m_neutral, "neutral"), (self.m_dist, "distracting")):
                ms = v.ms.get(k, 0)
                m.set(f(ms), f"{round(100 * ms / v.total)}% of tracked time")
        else:
            for m in (self.m_score, self.m_prod, self.m_neutral, self.m_dist):
                m.set("—")
            self.m_score.sub.setText("No tracked activity in this period")
        self.note.setText("")
        self.note.setVisible(False)

        _clear(self.cat_grid)
        for c, h in enumerate(("Category", "Class", "Time", "Share")):
            lb = QLabel(h)
            lb.setObjectName("muted")
            lb.setAlignment((Qt.AlignLeft if c == 0 else Qt.AlignRight) | Qt.AlignBottom)
            self.cat_grid.addWidget(lb, 0, c)
        if not v.cats:
            e = QLabel("No tracked activity in this period.")
            e.setObjectName("muted")
            self.cat_grid.addWidget(e, 1, 0, 1, 4)
        for r, (cat, ms, cls) in enumerate(v.cats, start=1):
            name = QLabel(f'<span style="color:{Categories.color(cat, d)}; font-weight:700;">&#9644;</span>&nbsp;'
                          f'{escape(Categories.name(cat))}')
            name.setTextFormat(Qt.RichText)
            cl = QLabel(PM.CLASS_LABEL[cls])
            cl.setStyleSheet(f"color: {class_color(cls, d)}; font-weight: 600;")
            cl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            tm = QLabel(f(ms))
            tm.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            sc = QWidget()
            sv = QHBoxLayout(sc)
            sv.setContentsMargins(0, 0, 0, 0)
            sv.setSpacing(T.SPACING[1])
            pct = QLabel(f"{100 * ms / v.total:.0f}%")
            bar = ShareBar()
            bar.set(ms / v.total, tokens)
            bar.setMinimumWidth(40)
            sv.addWidget(bar, 1)
            sv.addWidget(pct)
            for c, w in enumerate((name, cl, tm, sc)):
                self.cat_grid.addWidget(w, r, c)

        self.chart_card.setVisible(v.period != "day")
        if v.period != "day":
            self.chart_title.setText("Productivity by day")
            self.chart.head_fn = lambda b: [b.key.strftime("%A, %B %-d"), "Tracked: " + f(b.ms)] if b.ms else [b.key.strftime("%A, %B %-d"), "No tracked activity"]
            self.chart.axis_every = 1 if v.period == "week" else 5
            self.chart.set_bars(v.bars)
            used = [k for k in PM.CLASSES if any(k == s for b in v.bars for s, _ in b.parts)]
            self.chart_legend.setText(_legend([(PM.CLASS_LABEL[k], class_color(k, d)) for k in used], d))

        prod_only = [b._replace(parts=[(k, m) for k, m in b.parts if k == "productive"], ms=dict(b.parts).get("productive", 0))
                     for b in v.hours]
        self.hours.head_fn = lambda b: [f"{b.key:02d}:00–{b.key:02d}:59"]
        self.hours.set_bars(prod_only)
        if v.best_hours:
            self.hours_text.setText("Most productive: " + ", ".join(f"{h:02d}:00 ({f(ms)})" for h, ms in v.best_hours)
                                    + (" · total over the selected period" if v.period != "day" else ""))
        else:
            self.hours_text.setText("No productive time recorded in this period.")

        g = v.goals
        _clear(self.goal_grid)
        rows = []
        if v.period == "day":
            prod, dist = v.ms.get("productive", 0), v.ms.get("distracting", 0)
            if g["productive_min"]:
                rows.append((f"Productive time: at least {f(g['productive_min'] * 60000)}", f(prod),
                             prod / (g["productive_min"] * 60000), prod >= g["productive_min"] * 60000))
            if g["distracting_min"]:
                lim = g["distracting_min"] * 60000
                rows.append((f"Distracting time: at most {f(lim)}", f(dist), min(1.0, dist / lim), dist <= lim))
        else:
            if g["productive_min"]:
                rows.append((f"Productive goal ({f(g['productive_min'] * 60000)}/day)",
                             f"met on {g['productive_met']} of {g['days']} days",
                             g["productive_met"] / g["days"] if g["days"] else 0, g["productive_met"] == g["days"] and g["days"] > 0))
            if g["distracting_min"]:
                rows.append((f"Distracting limit ({f(g['distracting_min'] * 60000)}/day)",
                             f"kept on {g['distracting_ok']} of {g['days']} days",
                             g["distracting_ok"] / g["days"] if g["days"] else 0, g["distracting_ok"] == g["days"] and g["days"] > 0))
        if not rows:
            e = QLabel("No goals set.")
            e.setObjectName("muted")
            self.goal_grid.addWidget(e, 0, 0)
        for r, (label, val, frac, ok) in enumerate(rows):
            self.goal_grid.addWidget(QLabel(label), 2 * r, 0)
            vl = QLabel(val)
            vl.setAlignment(Qt.AlignRight)
            vl.setStyleSheet(f"font-weight: 600; color: {tokens.good if ok else tokens.text};")
            self.goal_grid.addWidget(vl, 2 * r, 1)
            bar = ShareBar()
            bar.set(frac, tokens)
            self.goal_grid.addWidget(bar, 2 * r + 1, 0, 1, 2)
        self.goal_grid.setColumnStretch(0, 1)

        c = v.compare or {}
        def pts(x):
            return "unavailable" if x is None else f"{x:+d} points"
        def pct(x):
            return "unavailable" if x is None else f"{x:+.1f}%"
        self.cmp_text.setText(f"Score {pts(c.get('score'))}   ·   Productive time {pct(c.get('productive'))}   (vs {c.get('label', 'previous period')})")
        self.cmp_note.setText(c.get("note", ""))
        self.cmp_note.setVisible(bool(c.get("note")))

        _clear(self.rep_box)
        reps = prod_report.list_reports(store)[:6]
        if not reps:
            e = QLabel("No weekly report yet. One is created after local Monday 00:00 for the previous week.")
            e.setObjectName("muted")
            e.setWordWrap(True)
            self.rep_box.addWidget(e)
        for r in reps:
            line = QWidget()
            h = QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            score = "no score" if r["score"] is None else f"score {r['score']}"
            h.addWidget(QLabel(f"{r['period_start']} – {r['period_end']}   {score} · productive {f(r['productive_ms'])}"), 1)
            b = FlatButton("Open")
            b.setAccessibleName(f"Open productivity report {r['period_start']}")
            path = r.get("file")
            b.setEnabled(bool(path and os.path.exists(path)))
            b.clicked.connect(lambda _=False, p=path: QDesktopServices.openUrl(QUrl.fromLocalFile(p)))
            h.addWidget(b)
            self.rep_box.addWidget(line)


class StateStrip(QWidget):
    """One local day as a coloured strip (Active / Idle / Locked / Asleep / On / Off). Hover for exact times."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(78)
        self.setMouseTracking(True)
        self.segs, self.a, self.b, self.tokens = [], 0, 1, T.LIGHT
        self.hover = None

    def set_data(self, segs, a, b, tokens):
        self.segs, self.a, self.b, self.tokens = segs, a, b, tokens
        self.setAccessibleDescription("; ".join(f"{PC.LABEL[s.state]} {self._span(s)}" for s in segs if s.state != "nodata"))
        self.update()

    def _plot(self):
        return QRectF(4, 6, self.width() - 8, 40)

    def _span(self, s):
        f = lambda ms: datetime.fromtimestamp(ms / 1000).strftime("%H:%M")
        return f"{f(s.start)}–{f(s.end)} · {fmt_duration(s.end - s.start)}"

    def _x(self, ms):
        r = self._plot()
        return r.left() + r.width() * (ms - self.a) / max(1, self.b - self.a)

    def paintEvent(self, _):
        t, p = self.tokens, QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self._plot()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t.track))
        p.drawRoundedRect(r, 6, 6)
        p.save()
        from PySide6.QtGui import QPainterPath
        clip = QPainterPath()
        clip.addRoundedRect(r, 6, 6)
        p.setClipPath(clip)
        for s in self.segs:
            x0, x1 = self._x(s.start), self._x(s.end)
            box = QRectF(x0, r.top(), max(1.0, x1 - x0), r.height())
            if s.state == "nodata":
                continue
            if s.state == "on":
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(QColor(t.muted), Qt.BDiagPattern))
                p.drawRect(box)
                continue
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(state_color(s.state, t.dark)))
            p.drawRect(box)
        if self.hover is not None:
            s = self.segs[self.hover]
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(t.text), 1.5))
            p.drawRect(QRectF(self._x(s.start), r.top(), max(1.0, self._x(s.end) - self._x(s.start)), r.height()))
        p.restore()
        p.setPen(QColor(t.muted))
        p.setFont(font(T.SIZE_SMALL - 1))
        for h in range(0, 24, 3):
            x = r.left() + r.width() * h / 24
            p.drawText(QRectF(max(x - 14, 0), r.bottom() + 6, 28, 16), Qt.AlignCenter, f"{h:02d}")

    def _seg_at(self, x):
        r = self._plot()
        if not r.left() <= x <= r.right():
            return None
        ms = self.a + (x - r.left()) / r.width() * (self.b - self.a)
        return next((i for i, s in enumerate(self.segs) if s.start <= ms < s.end), None)

    def mouseMoveEvent(self, e):
        i = self._seg_at(e.position().x())
        if i != self.hover:
            self.hover = i
            self.update()
        if i is None:
            QToolTip.hideText()
            return
        s = self.segs[i]
        d = self.tokens.dark
        col = state_color(s.state, d) if s.state not in ("nodata",) else self.tokens.muted
        QToolTip.showText(e.globalPosition().toPoint(),
                          f'<span style="color:{col}; font-weight:700;">&#9644;</span>&nbsp;{escape(PC.LABEL[s.state])}<br>'
                          f"{escape(self._span(s))}", self)

    def leaveEvent(self, _):
        self.hover = None
        QToolTip.hideText()
        self.update()


class PcTimelinePage(QWidget):
    def __init__(self):
        super().__init__()
        self.events_limit = 12
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(T.SPACING[3])

        self.metrics = Card()
        row = QHBoxLayout()
        row.setSpacing(T.SPACING[4])
        self.m_up, self.m_act = Metric("Uptime (awake)"), Metric("Active")
        self.m_inact, self.m_sleep = Metric("Inactive"), Metric("Asleep")
        for m in (self.m_up, self.m_act, self.m_inact, self.m_sleep):
            row.addWidget(m, 1)
        self.metrics.lay.addLayout(row)
        self.counts = QLabel("")
        self.counts.setObjectName("muted")
        self.counts.setWordWrap(True)
        self.note = QLabel("")
        self.note.setObjectName("note")
        self.note.setWordWrap(True)
        self.metrics.lay.addWidget(self.counts)
        self.metrics.lay.addWidget(self.note)
        lay.addWidget(self.metrics)

        self.tl_card = Card()
        self.tl_title = QLabel("Timeline")
        self.tl_title.setObjectName("cardTitle")
        self.strip = StateStrip()
        self.chart = BarChart(height=170, selectable=False)
        self.chart.color_fn = state_color
        self.chart.name_fn = lambda s: PC.LABEL.get(s, s)
        self.chart.value_fn = fmt_duration
        self.legend = QLabel("")
        self.legend.setObjectName("muted")
        self.legend.setTextFormat(Qt.RichText)
        self.legend.setWordWrap(True)
        for w in (self.tl_title, self.strip, self.chart, self.legend):
            self.tl_card.lay.addWidget(w)
        lay.addWidget(self.tl_card)

        self.ev_card = Card()
        t = QLabel("Event history")
        t.setObjectName("cardTitle")
        self.ev_card.lay.addWidget(t)
        self.ev_box = QVBoxLayout()
        self.ev_box.setSpacing(T.SPACING[1])
        self.ev_card.lay.addLayout(self.ev_box)
        self.more = FlatButton("Show more")
        self.more.clicked.connect(self._toggle_more)
        self.ev_card.lay.addWidget(self.more, 0, Qt.AlignLeft)
        self.src = QLabel("Power events (start, shutdown, restart, sleep, wake) come from the systemd journal. "
                          "Lock, idle and active states are recorded by the collector.")
        self.src.setObjectName("muted")
        self.src.setWordWrap(True)
        self.ev_card.lay.addWidget(self.src)
        lay.addWidget(self.ev_card)
        self._last = None

    def _toggle_more(self):
        self.events_limit = 12 if self.events_limit > 12 else 60
        if self._last:
            self._fill_events(*self._last)

    def _fill_events(self, v, tokens):
        _clear(self.ev_box)
        d = tokens.dark
        today = datetime.now().date()
        if not v.events:
            e = QLabel("No events in this period.")
            e.setObjectName("muted")
            self.ev_box.addWidget(e)
        col = {"boot": "active", "shutdown": "sleep", "restart": "locked", "unclean": None, "sleep": "sleep", "wake": "active",
               "locked": "locked", "idle": "idle", "active": "active"}
        for ev in v.events[:self.events_limit]:
            when = datetime.fromtimestamp(ev.utc_ms / 1000)
            stamp = when.strftime("%H:%M:%S") if when.date() == today else when.strftime("%b %-d, %H:%M")
            c = tokens.bad if col.get(ev.kind) is None else state_color(col[ev.kind], d)
            line = QWidget()
            h = QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(T.SPACING[2])
            ts = QLabel(stamp)
            ts.setObjectName("muted")
            ts.setMinimumWidth(96)
            dot = QLabel(f'<span style="color:{c}; font-weight:700;">&#9679;</span>')
            dot.setTextFormat(Qt.RichText)
            txt = QLabel(ev.text)
            txt.setStyleSheet("font-weight: 600;")
            det = QLabel(ev.detail)
            det.setObjectName("muted")
            det.setWordWrap(True)
            h.addWidget(ts)
            h.addWidget(dot)
            h.addWidget(txt)
            h.addWidget(det, 1)
            self.ev_box.addWidget(line)
        self.more.setVisible(len(v.events) > 12)
        self.more.setText("Show less" if self.events_limit > 12 else f"Show more ({len(v.events) - 12} more)")

    def show_view(self, v, tokens):
        d = tokens.dark
        self.chart.set_tokens(tokens)
        self._last = (v, tokens)
        f = fmt_duration
        tot = v.totals
        awake = sum(tot.get(k, 0) for k in PC.AWAKE)
        inactive = tot.get("idle", 0) + tot.get("locked", 0)
        tracked = tot.get("active", 0) + inactive
        if not v.has_data:
            for m in (self.m_up, self.m_act, self.m_inact, self.m_sleep):
                m.set("—")
            self.m_up.sub.setText("No power history available for this period")
        else:
            since = ""
            if v.running_since and v.period == "day" and v.first == datetime.now().date():
                since = "Running since " + datetime.fromtimestamp(v.running_since / 1000).strftime("%H:%M")
            self.m_up.set(f(awake), since or "Powered on and awake")
            self.m_act.set(f(tot.get("active", 0)),
                           f"{round(100 * tot.get('active', 0) / tracked)}% of tracked awake time" if tracked else "No activity data")
            self.m_inact.set(f(inactive), f"Idle {f(tot.get('idle', 0))} · Locked {f(tot.get('locked', 0))}")
            self.m_sleep.set(f(tot.get("sleep", 0)), f"Powered off {f(tot.get('off', 0))}")
        c = v.counts
        parts = [f"{c['boots']} start{'s' if c['boots'] != 1 else ''}", f"{c['restarts']} restart{'s' if c['restarts'] != 1 else ''}",
                 f"{c['shutdowns']} shutdown{'s' if c['shutdowns'] != 1 else ''}", f"{c['sleeps']} sleep{'s' if c['sleeps'] != 1 else ''}"]
        if c["unclean"]:
            parts.append(f"{c['unclean']} unexpected power-off{'s' if c['unclean'] != 1 else ''}")
        self.counts.setText(" · ".join(parts) if v.has_data else "")
        self.note.setText(v.tracked_note)
        self.note.setVisible(bool(v.tracked_note))

        is_day = v.period == "day"
        self.strip.setVisible(is_day)
        self.chart.setVisible(not is_day)
        self.tl_title.setText("Timeline of the day" if is_day else "Hours per day by state")
        if is_day:
            a, b = usage.range_ms(v.first, v.last)
            self.strip.set_data(v.segs, a, b, tokens)
        else:
            self.chart.y_max = 24 * 3600_000
            self.chart.axis_every = 1 if v.period == "week" else 5
            self.chart.head_fn = lambda b: [b.key.strftime("%A, %B %-d")] + ([] if b.ms else ["No power history"])
            self.chart.set_bars(v.bars)
        present = [s for s in PC.STATES if tot.get(s) and not (is_day and s == "on")]
        items = [(PC.LABEL[s], state_color(s, d)) for s in present]
        self.legend.setText(_legend(items, d) + ("&nbsp;&nbsp;▨ On, no activity data" if is_day and tot.get("on") else ""))
        self._fill_events(v, tokens)
