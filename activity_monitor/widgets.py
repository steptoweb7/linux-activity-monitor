"""Reusable dashboard widgets: Sidebar, PeriodPicker, UsageSummary, HourlyChart/BarChart, UsageTable."""
import time
from datetime import date, timedelta

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QToolTip, QVBoxLayout,
                               QWidget)

from . import theme as T
from .categories import Categories
from .usage import fmt_duration


def font(px, weight=QFont.Normal):
    f = QFont(T.FONT_FAMILY)
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


class Themed:
    """Mixin: widgets repaint from the current tokens."""
    tokens = T.LIGHT

    def set_tokens(self, tokens):
        self.tokens = tokens
        self.update()


def icon_for(name):
    ic = QIcon.fromTheme(name) if name else QIcon()
    return ic if not ic.isNull() else None


def paint_app_icon(p, rect, icon_name, category, label, tokens):
    ic = icon_for(icon_name)
    if ic:
        ic.paint(p, rect.toRect())
        return
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(Categories.color(category, tokens.dark)))
    p.drawRoundedRect(rect, rect.width() * 0.28, rect.width() * 0.28)
    p.setPen(QColor("#FFFFFF"))
    p.setFont(font(int(rect.height() * 0.5), QFont.DemiBold))
    p.drawText(rect, Qt.AlignCenter, (label[:1] or "?").upper())


class Card(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(T.PAD - 4, T.PAD - 8, T.PAD - 4, T.PAD - 8)
        self.lay.setSpacing(T.SPACING[2])


class Segmented(QWidget, Themed):
    changed = Signal(str)

    def __init__(self, options, current, parent=None):
        super().__init__(parent)
        self.options, self.current, self.hover = options, current, None
        self.setFixedHeight(32)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("Period")
        self.setFixedWidth(88 * len(options))

    def _rect(self, i):
        w = self.width() / len(self.options)
        return QRectF(i * w, 0, w, self.height())

    def paintEvent(self, _):
        t, p = self.tokens, QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t.track))
        p.drawRoundedRect(self.rect(), 9, 9)
        for i, (key, label) in enumerate(self.options):
            r = self._rect(i).adjusted(2, 2, -2, -2)
            if key == self.current:
                p.setBrush(QColor(t.card))
                p.setPen(QPen(QColor(t.border), 1))
                p.drawRoundedRect(r, 7, 7)
            p.setPen(QColor(t.text if key == self.current else t.muted))
            p.setFont(font(T.SIZE_BODY - 1, QFont.DemiBold if key == self.current else QFont.Normal))
            p.drawText(r, Qt.AlignCenter, label)
        if self.hasFocus():
            p.setPen(QPen(QColor(t.accent), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 9, 9)

    def _index_at(self, x):
        return max(0, min(len(self.options) - 1, int(x / (self.width() / len(self.options)))))

    def mousePressEvent(self, e):
        self.select(self.options[self._index_at(e.position().x())][0])

    def select(self, key):
        if key != self.current:
            self.current = key
            self.update()
            self.changed.emit(key)

    def keyPressEvent(self, e):
        keys = [k for k, _ in self.options]
        i = keys.index(self.current)
        if e.key() in (Qt.Key_Left, Qt.Key_Up) and i > 0:
            self.select(keys[i - 1])
        elif e.key() in (Qt.Key_Right, Qt.Key_Down) and i < len(keys) - 1:
            self.select(keys[i + 1])
        else:
            super().keyPressEvent(e)


class Toggle(QWidget, Themed):
    toggled = Signal(bool)

    def __init__(self, on=False, name="", parent=None):
        super().__init__(parent)
        self.on = on
        self.setFixedSize(44, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(name)

    def paintEvent(self, _):
        t, p = self.tokens, QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(t.good if self.on else t.select_bg if False else t.border))
        p.drawRoundedRect(self.rect(), 13, 13)
        p.setBrush(QColor("#FFFFFF"))
        x = 21 if self.on else 3
        p.drawEllipse(QRectF(x, 3, 20, 20))
        if self.hasFocus():
            p.setPen(QPen(QColor(t.accent), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 12, 12)

    def set_on(self, on):
        self.on = on
        self.update()

    def mousePressEvent(self, _):
        self.on = not self.on
        self.update()
        self.toggled.emit(self.on)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.mousePressEvent(None)
        else:
            super().keyPressEvent(e)


class Sidebar(QWidget, Themed):
    navigate = Signal(str)
    ITEMS = (("overview", "Overview", ("view-statistics", "office-chart-bar")),
             ("apps", "Apps & websites", ("view-list-icons", "applications-all")),
             ("categories", "Categories", ("tag", "view-list-details")),
             ("timeline", "Timeline", ("view-calendar-timeline", "view-calendar")),
             ("productivity", "Productivity Insights", ("office-chart-line", "view-statistics", "chart-line")),
             ("pc", "PC Activity Timeline", ("computer", "preferences-system-time", "view-history")),
             ("power", "Power Usage", ("battery-profile-performance", "preferences-system-power", "battery")),
             ("settings", "Settings", ("configure", "preferences-system")))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(T.SIDEBAR_W)
        self.current, self.status = "overview", ("Checking…", "muted")
        self.setFocusPolicy(Qt.StrongFocus)
        self.focus_i = 0
        self.setAccessibleName("Sidebar")

    def sizeHint(self):
        return QSize(T.SIDEBAR_W, 400)

    def item_rect(self, i):
        return QRectF(12, 64 + i * 38, self.width() - 24, 34)

    def paintEvent(self, _):
        t, p = self.tokens, QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(t.sidebar))
        p.setPen(QColor(t.text))
        p.setFont(font(15, QFont.Bold))
        p.drawText(QRectF(20, 20, self.width() - 40, 28), Qt.AlignVCenter | Qt.AlignLeft, "Activity")
        for i, (key, label, names) in enumerate(self.ITEMS):
            r = self.item_rect(i)
            sel = key == self.current
            if sel:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(t.accent))
                p.drawRoundedRect(r, 8, 8)
            fg = QColor("#FFFFFF") if sel else QColor(t.text)
            ic = next((icon_for(n) for n in names if icon_for(n)), None)
            if ic:
                ic.paint(p, QRectF(r.left() + 10, r.top() + 8, 18, 18).toRect())
            p.setPen(fg)
            p.setFont(font(T.SIZE_BODY, QFont.DemiBold if sel else QFont.Normal))
            p.drawText(QRectF(r.left() + (38 if ic else 12), r.top(), r.width() - 44, r.height()),
                       Qt.AlignVCenter | Qt.AlignLeft, label)
            if self.hasFocus() and i == self.focus_i:
                p.setPen(QPen(QColor(t.accent_text if not sel else "#FFFFFF"), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 8, 8)
        text, kind = self.status
        color = QColor(getattr(t, kind, t.muted))
        base = self.height() - 40
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(28, base + 12), 5, 5)
        p.setPen(QColor(t.text))
        p.setFont(font(T.SIZE_SMALL + 1))
        p.drawText(QRectF(42, base, self.width() - 54, 24), Qt.AlignVCenter | Qt.AlignLeft, text)

    def set_status(self, text, kind):
        self.status = (text, kind)
        self.setAccessibleDescription(text)
        self.update()

    def mousePressEvent(self, e):
        for i, (key, *_r) in enumerate(self.ITEMS):
            if self.item_rect(i).contains(e.position()):
                self.focus_i = i
                self.select(key)

    def select(self, key):
        self.current = key
        self.update()
        self.navigate.emit(key)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Down, Qt.Key_Up):
            self.focus_i = (self.focus_i + (1 if e.key() == Qt.Key_Down else -1)) % len(self.ITEMS)
            self.update()
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.select(self.ITEMS[self.focus_i][0])
        else:
            super().keyPressEvent(e)


class FlatButton(QPushButton):
    def __init__(self, text, accent=False, parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("accent", accent)
        self.setFixedHeight(32)


class PeriodPicker(QWidget):
    """Title row + Day/Week/Month + date navigation + Today."""
    period_changed = Signal(str)
    anchor_changed = Signal(object)

    def __init__(self, title="Screen Time", parent=None):
        super().__init__(parent)
        self.period, self.anchor = "day", date.today()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(T.SPACING[2])
        self.title = QLabel(title)
        self.title.setObjectName("title")
        outer.addWidget(self.title)
        row = QHBoxLayout()
        row.setSpacing(T.SPACING[2])
        self.seg = Segmented((("day", "Day"), ("week", "Week"), ("month", "Month")), "day")
        self.seg.changed.connect(self._period)
        row.addWidget(self.seg)
        row.addStretch(1)
        self.prev = FlatButton("‹")
        self.prev.setFixedWidth(32)
        self.prev.setAccessibleName("Previous period")
        self.prev.clicked.connect(lambda: self.step(-1))
        self.label = QLabel()
        self.label.setObjectName("date")
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setMinimumWidth(190)
        self.next = FlatButton("›")
        self.next.setFixedWidth(32)
        self.next.setAccessibleName("Next period")
        self.next.clicked.connect(lambda: self.step(1))
        self.today = FlatButton("Today", True)
        self.today.clicked.connect(self.go_today)
        for w in (self.prev, self.label, self.next, self.today):
            row.addWidget(w)
        outer.addLayout(row)
        self._text()

    def _text(self):
        a = self.anchor
        if self.period == "day":
            s = a.strftime("%A, %B ") + str(a.day)
        elif self.period == "week":
            mon = a - timedelta(days=a.weekday())
            sun = mon + timedelta(days=6)
            s = f"{mon.strftime('%b')} {mon.day} – {sun.strftime('%b')} {sun.day}" if mon.month != sun.month \
                else f"{mon.strftime('%B')} {mon.day} – {sun.day}"
        else:
            s = a.strftime("%B %Y")
        self.label.setText(s)
        self.label.setAccessibleName("Selected period: " + s)
        self.next.setEnabled(self._next_start() <= date.today())
        self.today.setEnabled(not self._contains_today())

    def _contains_today(self):
        from .usage import period_range
        f, l = period_range(self.period, self.anchor)
        return f <= date.today() <= l

    def _next_start(self):
        from .usage import period_range
        return period_range(self.period, self.anchor)[1] + timedelta(days=1)

    def _period(self, key):
        self.period = key
        self._text()
        self.period_changed.emit(key)

    def set_anchor(self, d, emit=True):
        self.anchor = min(d, date.today())
        self._text()
        if emit:
            self.anchor_changed.emit(self.anchor)

    def step(self, direction):
        from .usage import period_range
        f, l = period_range(self.period, self.anchor)
        if direction > 0:
            nxt = l + timedelta(days=1)
            if nxt > date.today():
                return
        else:
            nxt = f - timedelta(days=1)
        self.set_anchor(nxt if self.period == "day" else period_range(self.period, nxt)[0])

    def go_today(self):
        self.set_anchor(date.today())


class BarChart(QWidget, Themed):
    """Stacked bars coloured by category. Select with click/Enter; hover shows exact values."""
    selected = Signal(object)

    def __init__(self, parent=None, height=140, axis_every=1, selectable=True):
        super().__init__(parent)
        self.bars, self.sel, self.focus_i, self.hover_i = [], None, None, None
        self.axis_every, self.selectable = axis_every, selectable
        self.setMinimumHeight(height)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus if selectable else Qt.NoFocus)
        self.head_fn = lambda b: []          # header lines of the tooltip for a bar
        self.color_fn = lambda cat, dark: Categories.color(cat, dark)   # series colour (same call for bars and tooltip)
        self.name_fn = Categories.name
        self.value_fn = fmt_duration
        self.hatch_nodata = False
        self.highlight_key = None
        self.y_max = None
        self.axis_fn = None                 # optional: value -> text for the y-axis labels (reserves a left margin)

    def tooltip_fn(self, b):
        """Plain text (accessibility): header lines, then 'Category: duration'."""
        return "\n".join(list(self.head_fn(b)) + [f"{self.name_fn(c)}: {self.value_fn(m)}" for c, m in b.parts])

    def tooltip_html(self, b):
        """Rich tooltip: each category row starts with a dash in the exact colour the chart uses."""
        from html import escape
        rows = [escape(h) for h in self.head_fn(b)]
        for cat, ms in b.parts:
            color = self.color_fn(cat, self.tokens.dark)  # same palette call as paintEvent
            rows.append(f'<span style="color:{color}; font-weight:700;">&#9644;</span>&nbsp;'
                        f'{escape(self.name_fn(cat))}: {escape(self.value_fn(ms))}')
        return "<br>".join(rows)

    def set_bars(self, bars, sel=None, highlight=None):
        self.bars, self.sel, self.highlight_key = list(bars), sel, highlight
        self.setAccessibleDescription("; ".join(self.tooltip_fn(b).replace("\n", ", ") for b in self.bars if not b.future))
        self.update()

    def _plot(self):
        left = 58 if self.axis_fn else 4
        return QRectF(left, 6, self.width() - left - 4, self.height() - 6 - 22)

    def _geom(self, i):
        r, n = self._plot(), max(len(self.bars), 1)
        slot = r.width() / n
        w = min(slot * 0.62, 34)
        return QRectF(r.left() + slot * i + (slot - w) / 2, r.top(), w, r.height()), slot

    def paintEvent(self, _):
        t, p = self.tokens, QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self._plot()
        peak = self.y_max or max((b.ms for b in self.bars), default=0) or 1
        p.setPen(QPen(QColor(t.border), 1))
        for frac in (0.0, 0.5, 1.0):  # axis guide lines
            y = r.bottom() - r.height() * frac
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        if self.axis_fn:                                  # y-axis scale: the bars are auto-scaled, so show the values
            p.setPen(QColor(t.muted))
            p.setFont(font(T.SIZE_SMALL - 1))
            for frac in (0.0, 0.5, 1.0):
                y = r.bottom() - r.height() * frac
                p.drawText(QRectF(0, y - 8, r.left() - 6, 16), Qt.AlignRight | Qt.AlignVCenter,
                           self.axis_fn(peak * frac))
        for i, b in enumerate(self.bars):
            col, _slot = self._geom(i)
            dim = self.sel is not None and b.key != self.sel
            if not b.future and not b.nodata and b.ms > 0:
                total_h = max(r.height() * b.ms / peak, 3)
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(col.left(), r.bottom() - total_h, col.width(), total_h + 6), 5, 5)
                p.save()
                p.setClipPath(clip)
                p.setPen(Qt.NoPen)
                y = r.bottom()
                for cat, ms in b.parts:
                    seg = total_h * ms / b.ms
                    color = QColor(self.color_fn(cat, t.dark))
                    if dim:
                        color.setAlphaF(0.35)
                    p.setBrush(color)
                    p.drawRect(QRectF(col.left(), y - seg, col.width(), seg))
                    p.setBrush(QColor(t.card))  # 1 px separator between categories
                    p.drawRect(QRectF(col.left(), y - seg, col.width(), 1))
                    y -= seg
                p.restore()
            elif self.hatch_nodata and b.nodata:      # missing data: neutral hatch, never a zero-height bar
                p.setPen(QPen(QColor(t.border), 1))
                p.setBrush(QBrush(QColor(t.border), Qt.BDiagPattern))
                p.drawRoundedRect(QRectF(col.left(), r.top() + r.height() * 0.55, col.width(), r.height() * 0.45), 3, 3)
            else:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(t.track))
                p.drawRoundedRect(QRectF(col.left(), r.bottom() - 3, col.width(), 3), 1.5, 1.5)
            if b.key == self.highlight_key or b.key == self.sel:
                p.setPen(QPen(QColor(t.accent), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(col.adjusted(-3, -3, 3, 3), 6, 6)
            if self.hasFocus() and i == self.focus_i:
                p.setPen(QPen(QColor(t.accent_text), 2, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(col.adjusted(-4, -4, 4, 4), 6, 6)
            if i % self.axis_every == 0:
                strong = b.key == self.highlight_key
                p.setPen(QColor(t.accent_text if strong else t.muted))
                p.setFont(font(T.SIZE_SMALL - 1, QFont.DemiBold if strong else QFont.Normal))
                slot_rect = QRectF(col.center().x() - 18, r.bottom() + 4, 36, 16)
                p.drawText(slot_rect, Qt.AlignCenter, b.label)

    def _index_at(self, x):
        r, n = self._plot(), max(len(self.bars), 1)
        i = int((x - r.left()) / (r.width() / n))
        return i if 0 <= i < len(self.bars) else None

    def mouseMoveEvent(self, e):
        i = self._index_at(e.position().x())
        if i != self.hover_i:
            self.hover_i = i
        if i is not None and not self.bars[i].future:
            QToolTip.showText(e.globalPosition().toPoint(), self.tooltip_html(self.bars[i]), self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, _):
        QToolTip.hideText()

    def mousePressEvent(self, e):
        i = self._index_at(e.position().x())
        if self.selectable and i is not None and not self.bars[i].future:
            self.focus_i = i
            self._choose(i)

    def _choose(self, i):
        key = self.bars[i].key
        self.sel = None if key == self.sel else key
        self.update()
        self.selected.emit(self.sel)

    def focusInEvent(self, e):
        if self.focus_i is None and self.bars:
            self.focus_i = max((i for i, b in enumerate(self.bars) if not b.future), default=0)
        super().focusInEvent(e)

    def keyPressEvent(self, e):
        n = len(self.bars)
        if not n or not self.selectable:
            return super().keyPressEvent(e)
        i = self.focus_i if self.focus_i is not None else 0
        if e.key() == Qt.Key_Right:
            self.focus_i = min(i + 1, n - 1)
        elif e.key() == Qt.Key_Left:
            self.focus_i = max(i - 1, 0)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and not self.bars[i].future:
            return self._choose(i)
        elif e.key() == Qt.Key_Escape and self.sel is not None:
            self.sel = None
            self.selected.emit(None)
        else:
            return super().keyPressEvent(e)
        b = self.bars[self.focus_i]
        QToolTip.showText(self.mapToGlobal(self.rect().center()), self.tooltip_html(b), self)
        self.update()


class UsageSummary(Card):
    """'Active usage' card: big total (+ daily average) and the context bars (week / month)."""
    day_selected = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        head = QLabel("Active usage")
        head.setObjectName("cardTitle")
        self.lay.addWidget(head)
        row = QHBoxLayout()
        row.setSpacing(T.SPACING[4])
        left = QVBoxLayout()
        left.setSpacing(2)
        self.metric_label = QLabel("0m")
        self.metric_label.setObjectName("metric")
        self.sub = QLabel("")
        self.sub.setObjectName("muted")
        self.note = QLabel("")
        self.note.setObjectName("note")
        self.note.setWordWrap(True)
        left.addWidget(self.metric_label)
        left.addWidget(self.sub)
        left.addWidget(self.note)
        left.addStretch(1)
        lw = QWidget()
        lw.setLayout(left)
        lw.setFixedWidth(210)
        row.addWidget(lw)
        self.chart = BarChart(height=150)
        self.chart.selected.connect(self.day_selected)
        row.addWidget(self.chart, 1)
        self.lay.addLayout(row)

    def show_view(self, v, tokens, selected):
        self.chart.set_tokens(tokens)
        self.chart.axis_every = 1 if len(v.ctx_bars) <= 7 else 5
        self.chart.head_fn = lambda b: [b.key.strftime('%A, %B %-d'),
                                        f"{fmt_duration(b.ms)} active" if not b.nodata else "No data"]
        highlight = v.selected_day if v.period == "day" else None
        self.chart.set_bars(v.ctx_bars, selected, highlight)
        self.metric_label.setText(fmt_duration(v.total) if v.has_data or v.first_data else "—")
        if v.selected_day and v.period != "day":
            self.sub.setText(v.selected_day.strftime("%A, %B %-d"))
        elif v.period != "day":
            self.sub.setText(f"Daily average {fmt_duration(v.daily_avg)}")
            self.sub.setToolTip(f"Total ÷ {v.avg_days} elapsed day(s), including days with no use")
        else:
            self.sub.setText("")
        self.note.setText(v.coverage_note)
        self.note.setVisible(bool(v.coverage_note))


def fmt_clock(ms):
    """Live uptime: '2h 05m 13s' (days shown when over 24 h)."""
    s = max(0, int(ms // 1000))
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return (f"{d}d " if d else "") + f"{h}h {m:02d}m {s:02d}s"


class UptimeCard(Card):
    """Overview: 'Current Uptime' (since the last boot, ticking every second) and 'Daily Uptime' (awake time of the
    selected day, summed over all boots), with a per-day chart for week/month. Sleep and power-off are not counted."""
    TITLES = {"day": "Daily Uptime", "week": "Weekly Uptime", "month": "Monthly Uptime"}

    def __init__(self, parent=None):
        super().__init__(parent)
        head = QLabel("PC uptime")
        head.setObjectName("cardTitle")
        self.lay.addWidget(head)
        row = QHBoxLayout()
        row.setSpacing(T.SPACING[4])
        self.cur_title, self.cur_value, self.cur_sub = self._block("Current Uptime")
        self.tot_title, self.tot_value, self.tot_sub = self._block("Daily Uptime")
        for blk in (self.cur_block, self.tot_block):
            blk.setFixedWidth(230)
            row.addWidget(blk)
        self.chart = BarChart(height=110, selectable=False)
        row.addWidget(self.chart, 1)
        self.tail = QWidget()                     # keeps the two blocks left-aligned when the chart is hidden (Day)
        row.addWidget(self.tail, 1)
        self.lay.addLayout(row)
        self.current_fn = lambda: None
        self._live = None                         # (total_ms, monotonic_s) while the shown range includes today
        self.tick = QTimer(self)
        self.tick.timeout.connect(self._update_current)
        self.tick.start(1000)

    def _block(self, title):
        t = QLabel(title)
        t.setObjectName("cardTitle")
        val = QLabel("—")
        val.setObjectName("metricSm")
        sub = QLabel("")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        lay = QVBoxLayout()
        lay.setSpacing(2)
        for w in (t, val, sub):
            lay.addWidget(w)
        lay.addStretch(1)
        box = QWidget()
        box.setLayout(lay)
        setattr(self, "cur_block" if title.startswith("Current") else "tot_block", box)
        return t, val, sub

    def _update_current(self):
        if self.isHidden():
            return
        if self._live:                            # Daily Uptime keeps counting between refreshes
            base, t0 = self._live
            self.tot_value.setText(fmt_duration(base + int((time.monotonic() - t0) * 1000)))
            self.tot_value.setAccessibleName(f"{self.tot_title.text()}: {self.tot_value.text()}")
        ms = self.current_fn()
        self.cur_value.setText("—" if ms is None else fmt_clock(ms))
        self.cur_value.setAccessibleName(f"Current Uptime: {self.cur_value.text()}")

    def show_view(self, v, tokens, current_fn):
        self.current_fn = current_fn
        self._live = (v.total, time.monotonic()) if v.live else None
        self._update_current()
        self.cur_sub.setText("Since the last start; sleep not counted")
        self.tot_title.setText(self.TITLES[v.period])
        self.tot_value.setText(fmt_duration(v.total) if v.has_data else "—")
        self.tot_value.setAccessibleName(f"{self.TITLES[v.period]}: {self.tot_value.text()}")
        if v.period == "day":
            sub = v.first.strftime("%A, %B %-d") + " · all starts, sleep not counted"
        else:
            sub = f"Daily average {fmt_duration(v.daily_avg)}"
        if v.locked >= 60_000:
            sub += f"\nScreen locked: {fmt_duration(v.locked)}"
        self.tot_sub.setText(sub)
        self.chart.setVisible(v.period != "day")
        self.tail.setVisible(v.period == "day")
        if v.period != "day":
            self.chart.set_tokens(tokens)
            self.chart.axis_every = 1 if len(v.bars) <= 7 else 5
            self.chart.color_fn = lambda cat, dark: tokens.accent
            self.chart.name_fn = lambda cat: "Uptime"
            self.chart.head_fn = lambda b: [b.key.strftime("%A, %B %-d")] + ([] if not b.nodata else ["No data"])
            self.chart.set_bars(v.bars)


class HourlyChart(Card):
    def __init__(self, parent=None):
        super().__init__(parent)
        head = QLabel("Hourly activity")
        head.setObjectName("cardTitle")
        self.lay.addWidget(head)
        self.chart = BarChart(height=150, axis_every=3, selectable=False)
        self.lay.addWidget(self.chart)
        self.empty = QLabel("")
        self.empty.setObjectName("muted")
        self.lay.addWidget(self.empty)

    def show_view(self, v, tokens):
        self.chart.set_tokens(tokens)
        self.chart.head_fn = lambda b: [f"{b.key[0].strftime('%a, %b %-d')}, {b.label}:00–{b.label}:59",
                                        f"{fmt_duration(b.ms)} active"]
        self.chart.set_bars(v.hour_bars)
        self.empty.setText("" if v.has_data else "No activity recorded for this day.")
        self.empty.setVisible(not v.has_data)


class UsageTable(Card):
    """Rows: icon, name, TIME, SHARE. Browser rows expand to their websites (children, never additive)."""
    open_item = Signal(str)

    def __init__(self, title="Most used", parent=None, clickable=True):
        super().__init__(parent)
        self.clickable, self.expanded, self.rows, self.tokens, self.icons = clickable, set(), [], T.LIGHT, {}
        self.title_label = QLabel(title)
        self.title_label.setObjectName("cardTitle")
        self.lay.addWidget(self.title_label)
        self.empty_text = "No data"
        self.canvas = _TableCanvas(self)
        self.lay.addWidget(self.canvas)

    def set_rows(self, rows, tokens, icons=None, empty="No data", limit=None, other_label="Other"):
        self.tokens, self.icons, self.empty_text = tokens, icons or {}, empty
        shown = list(rows)
        if limit and len(shown) > limit + 1:
            rest = shown[limit:]
            tot = sum(r.ms for r in rest)
            share_total = sum(r.share or 0 for r in rest)
            from .model import Row
            shown = shown[:limit] + [Row("", other_label, tot, share_total, "other", [])]
        self.rows = shown
        self.canvas.rebuild()


class _TableCanvas(QWidget):
    def __init__(self, table):
        super().__init__(table)
        self.table, self.items, self.hover, self.focus_i = table, [], None, 0
        self.sel = None              # identity of the selected row (read-only lists); survives refreshes
        self.kbd = False             # focus ring only while the keyboard is used, never after a mouse click
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    def rebuild(self):
        t, items = self.table, []
        for r in t.rows:
            items.append((r, 0))
            if r.key in t.expanded:
                items += [(c, 1) for c in r.children]
        self.items = items
        self.focus_i = min(self.focus_i, max(len(items) - 1, 0))
        n = max(len(items), 1)
        self.setMinimumHeight(T.ROW_H * n + 26)
        self.setMaximumHeight(T.ROW_H * n + 26)
        self.setAccessibleName(t.title_label.text())
        self.setAccessibleDescription("; ".join(f"{r.name} {fmt_duration(r.ms)}" for r, _ in items[:12]))
        self.update()

    def paintEvent(self, _):
        tk, tb = self.table.tokens, self.table
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        p.setFont(font(T.SIZE_SMALL - 1, QFont.DemiBold))
        p.setPen(QColor(tk.muted))
        p.drawText(QRectF(w - 210, 0, 80, 22), Qt.AlignRight | Qt.AlignVCenter, "TIME")
        p.drawText(QRectF(w - 112, 0, 100, 22), Qt.AlignRight | Qt.AlignVCenter, "SHARE")
        if not self.items:
            p.setFont(font(T.SIZE_BODY))
            p.drawText(QRectF(0, 26, w, T.ROW_H), Qt.AlignLeft | Qt.AlignVCenter, tb.empty_text)
            return
        for i, (r, depth) in enumerate(self.items):
            y = 26 + i * T.ROW_H
            row = QRectF(0, y, w, T.ROW_H)
            selected = not tb.clickable and self.sel is not None and self.sel == (r.key or r.name)
            if selected or i == self.hover:
                p.setPen(Qt.NoPen)
                c = QColor(tk.accent) if selected else QColor(tk.hover)
                if selected:
                    c.setAlphaF(0.16)
                p.setBrush(c)
                p.drawRoundedRect(row.adjusted(-6, 1, 6, -1), 8, 8)
            elif i:
                p.setPen(QPen(QColor(tk.border), 1))
                p.drawLine(QPointF(40 + depth * 24, y), QPointF(w, y))
            x = 4 + depth * 28
            if r.children and depth == 0:
                p.setPen(QColor(tk.muted))
                p.setFont(font(15))
                p.drawText(QRectF(x - 6, y, 18, T.ROW_H), Qt.AlignCenter, "▾" if r.key in tb.expanded else "▸")
            ix = x + 16
            if depth == 0:
                paint_app_icon(p, QRectF(ix, y + 8, 28, 28), tb.icons.get(r.key, ""), r.category, r.name, tk)
                tx = ix + 40
            else:
                tx = ix
            p.setPen(QColor(tk.text))
            p.setFont(font(T.SIZE_BODY, QFont.DemiBold if depth == 0 else QFont.Normal))
            fm = p.fontMetrics()
            p.drawText(QRectF(tx, y, w - tx - 220, T.ROW_H), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(r.name, Qt.ElideRight, int(w - tx - 220)))
            p.setFont(font(T.SIZE_BODY))
            p.drawText(QRectF(w - 210, y, 80, T.ROW_H), Qt.AlignRight | Qt.AlignVCenter, fmt_duration(r.ms))
            p.setPen(QColor(tk.muted))
            p.drawText(QRectF(w - 112, y, 100, T.ROW_H), Qt.AlignRight | Qt.AlignVCenter,
                       "–" if r.share is None else f"{round(r.share * 100)}%")
            if self.kbd and self.hasFocus() and i == self.focus_i:
                p.setPen(QPen(QColor(tk.accent_text), 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(row.adjusted(-6, 1, 6, -1), 8, 8)

    def _at(self, pos):
        i = int((pos.y() - 26) // T.ROW_H)
        return i if 0 <= i < len(self.items) and pos.y() >= 26 else None

    def mouseMoveEvent(self, e):
        i = self._at(e.position())
        if i != self.hover:
            self.hover = i
            self.setCursor(Qt.PointingHandCursor if i is not None and self.table.clickable else Qt.ArrowCursor)
            r = self.items[i][0] if i is not None else None
            self.setToolTip("" if r is None else f"{r.name}\n{fmt_duration(r.ms)}")     # full text of elided names
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        i = self._at(e.position())
        if i is not None:
            self.focus_i, self.kbd = i, False
            if not self.table.clickable:
                r = self.items[i][0]
                self.sel = r.key or r.name
                self.update()
            self._activate(i, e.position().x() < 24 + 28 * 0 + 20)

    def _activate(self, i, chevron=False):
        r, depth = self.items[i]
        tb = self.table
        if r.children and (chevron or not tb.clickable):
            tb.expanded ^= {r.key}
            self.rebuild()
        elif depth == 0 and tb.clickable and r.key:
            tb.open_item.emit(r.key)
        elif r.children:
            tb.expanded ^= {r.key}
            self.rebuild()

    def keyPressEvent(self, e):
        if not self.items:
            return super().keyPressEvent(e)
        self.kbd = True
        if e.key() == Qt.Key_Down:
            self.focus_i = min(self.focus_i + 1, len(self.items) - 1)
        elif e.key() == Qt.Key_Up:
            self.focus_i = max(self.focus_i - 1, 0)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._activate(self.focus_i)
        elif e.key() in (Qt.Key_Right, Qt.Key_Left):
            r, _d = self.items[self.focus_i]
            if r.children and (r.key in self.table.expanded) == (e.key() == Qt.Key_Left):
                self.table.expanded ^= {r.key}
                self.rebuild()
        else:
            return super().keyPressEvent(e)
        self.update()
