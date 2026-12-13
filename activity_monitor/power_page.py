"""Power Usage page: same cards, chart widget, tooltips and tokens as the rest of the dashboard."""
import os
from datetime import datetime

from PySide6.QtCore import QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import power as P
from . import power_model as M
from . import power_report
from . import theme as T
from .widgets import BarChart, Card, FlatButton, Segmented, paint_app_icon

SERIES_NAME = {k: v for k, v in P.QUALITY_LABEL.items()}


def series_color(series, dark):
    t = T.DARK if dark else T.LIGHT
    return {"measured_ac": t.good, "estimated_ac": t.accent, "estimated_ac_low": t.warn}.get(series, t.muted)


def fmt_energy_wh(wh):
    return f"{wh / 1000:.2f} kWh" if wh >= 100 else f"{wh:.0f} Wh"


CURRENCY = "USD"


def set_currency(code):
    global CURRENCY
    CURRENCY = (code or "USD").strip().upper() or "USD"


def fmt_money(x):
    return "—" if x is None else f"{P.money(x)} {CURRENCY}"


class Metric(QWidget):
    def __init__(self, title):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        self.title = QLabel(title)
        self.title.setObjectName("cardTitle")
        self.value = QLabel("—")
        self.value.setObjectName("metricSm")
        self.sub = QLabel("")
        self.sub.setObjectName("muted")
        self.sub.setWordWrap(True)
        for w in (self.title, self.value, self.sub):
            v.addWidget(w)

    def set(self, value, sub=""):
        self.value.setText(value)
        self.sub.setText(sub)
        self.value.setAccessibleName(f"{self.title.text()}: {value}")


class AppPowerCard(Card):
    """Per-app power block shown in an app's detail view. All values are estimates (see Power Usage page)."""

    def __init__(self):
        super().__init__()
        self.title = QLabel("Power usage")
        self.title.setObjectName("cardTitle")
        self.lay.addWidget(self.title)
        row = QHBoxLayout()
        self.m_energy, self.m_cost, self.m_share, self.m_live = (Metric("Energy"), Metric("Electricity cost"),
                                                                 Metric("Share of PC energy"), Metric("Live power"))
        for m in (self.m_energy, self.m_cost, self.m_share, self.m_live):
            row.addWidget(m, 1)
        self.lay.addLayout(row)
        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        self.lay.addWidget(self.note)

    def show_app(self, store, app_id, a_ms, b_ms, known, live, period_label):
        """Fill from the stored per-app hourly energy. Unavailable data is shown as N/A, never as zero."""
        set_currency(store.get("currency"))
        self.title.setText(f"Power usage · {period_label} · Estimated")
        top = M.top_apps(store, a_ms, b_ms, known, live, limit=100000)
        row = next((r for r in top.rows if r.app_id == app_id), None)
        if not top.has_data or row is None:
            for m in (self.m_energy, self.m_cost, self.m_share):
                m.set("N/A")
            live_w = (live or {}).get("apps", {}).get(app_id, {}).get("w") if live else None
            self.m_live.set("N/A" if live_w is None else f"{live_w:.0f} W")
            self.note.setText("No power data attributed to this app in this period (power monitoring off, sensor "
                              "unavailable, or the app was not running).")
            return
        self.m_energy.set(fmt_energy_wh(row.wh), f"CPU {fmt_energy_wh(row.cpu_wh)} · GPU {fmt_energy_wh(row.gpu_wh)}")
        self.m_cost.set(fmt_money(row.cost) if row.cost is not None else "N/A",
                        "Using your tariff" if row.cost is not None else "No tariff set for this period")
        self.m_share.set(f"{row.share * 100:.1f}%", "Of energy used by the PC")
        self.m_live.set("N/A" if row.live_w is None else f"{row.live_w:.0f} W", "Right now" if row.live_w is not None else "Shown for the current period")
        self.note.setText("Estimate: the PSU total is split by this app's measured CPU and GPU activity; "
                          "background processes of the app are included and counted once.")


class AppIcon(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(28, 28)
        self.icon, self.label, self.tokens = "", "?", T.LIGHT

    def set(self, icon, label, tokens):
        self.icon, self.label, self.tokens = icon, label, tokens
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_app_icon(p, QRectF(0, 0, 28, 28), self.icon, "other", self.label, self.tokens)


class ShareBar(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(6)
        self.frac, self.tokens = 0.0, T.LIGHT

    def set(self, frac, tokens):
        self.frac, self.tokens = max(0.0, min(1.0, frac)), tokens
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.tokens.track))
        p.drawRoundedRect(QRectF(0, 1, self.width(), 4), 2, 2)
        if self.frac > 0:
            p.setBrush(QColor(self.tokens.accent))
            p.drawRoundedRect(QRectF(0, 1, max(4.0, self.width() * self.frac), 4), 2, 2)


def fmt_w(w):
    return "—" if w is None else (f"{w:.0f}" if w >= 10 else f"{w:.1f}" if w >= 0.05 else "0")


def fmt_kwh(wh):
    return f"{wh / 1000:.3f}"


def fmt_cost(c):
    if c is None:
        return "—"
    if 0 < c < P.Decimal("0.01"):
        return "<0.01"
    return f"{P.money(c)}"


class PowerPage(QWidget):
    unit_changed = Signal(str)

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(T.SPACING[3])

        self.metrics_card = Card()
        row = QHBoxLayout()
        row.setSpacing(T.SPACING[4])
        self.m_energy, self.m_cost = Metric("Energy"), Metric("Electricity cost")
        self.m_avg, self.m_peak = Metric("Average power"), Metric("Peak power")
        for m in (self.m_energy, self.m_cost, self.m_avg, self.m_peak):
            row.addWidget(m, 1)
        self.metrics_card.lay.addLayout(row)
        self.note = QLabel("")
        self.note.setObjectName("note")
        self.note.setWordWrap(True)
        self.metrics_card.lay.addWidget(self.note)
        lay.addWidget(self.metrics_card)

        self.chart_card = Card()
        head = QHBoxLayout()
        self.chart_title = QLabel("Energy usage by hour")
        self.chart_title.setObjectName("cardTitle")
        self.unit = Segmented((("energy", "Energy"), ("cost", "Cost")), "energy")
        self.unit.setFixedWidth(160)
        self.unit.setAccessibleName("Chart unit")
        self.unit.changed.connect(self.unit_changed)
        head.addWidget(self.chart_title)
        head.addStretch(1)
        head.addWidget(self.unit)
        self.chart_card.lay.addLayout(head)
        self.chart = BarChart(height=170, selectable=False)
        self.chart.hatch_nodata = True
        self.chart.color_fn = series_color
        self.chart.name_fn = lambda s: SERIES_NAME.get(s, s)
        self.chart_card.lay.addWidget(self.chart)
        self.legend = QLabel("")
        self.legend.setObjectName("muted")
        self.legend.setTextFormat(Qt.RichText)
        self.chart_card.lay.addWidget(self.legend)
        lay.addWidget(self.chart_card)

        self.top_card = Card()
        th = QHBoxLayout()
        self.top_title = QLabel("Top 5 Energy Consumers")
        self.top_title.setObjectName("cardTitle")
        self.top_tag = QLabel("Estimated")
        self.top_tag.setObjectName("muted")
        th.addWidget(self.top_title)
        th.addStretch(1)
        th.addWidget(self.top_tag)
        self.top_card.lay.addLayout(th)
        self.top_grid = QGridLayout()
        self.top_grid.setHorizontalSpacing(T.SPACING[3])
        self.top_grid.setVerticalSpacing(T.SPACING[2])
        for c, (st, wd) in enumerate(((1, 120), (0, 76), (0, 92), (0, 84), (0, 92))):
            self.top_grid.setColumnStretch(c, st)
            self.top_grid.setColumnMinimumWidth(c, wd)
        self.top_card.lay.addLayout(self.top_grid)
        self.top_note = QLabel("")
        self.top_note.setObjectName("muted")
        self.top_note.setWordWrap(True)
        self.top_card.lay.addWidget(self.top_note)
        lay.addWidget(self.top_card)

        self.live_card = Card()
        t = QLabel("Live power")
        t.setObjectName("cardTitle")
        self.live_value = QLabel("—")
        self.live_value.setObjectName("metricSm")
        self.live_sub = QLabel("")
        self.live_sub.setObjectName("muted")
        self.live_sub.setWordWrap(True)
        self.tariff_line = QLabel("")
        self.tariff_line.setObjectName("muted")
        self.tariff_line.setWordWrap(True)
        for w in (t, self.live_value, self.live_sub, self.tariff_line):
            self.live_card.lay.addWidget(w)
        lay.addWidget(self.live_card)

        self.compare_card = Card()
        t2 = QLabel("Compared with previous period")
        t2.setObjectName("cardTitle")
        self.compare_text = QLabel("")
        self.compare_text.setWordWrap(True)
        self.compare_note = QLabel("")
        self.compare_note.setObjectName("muted")
        self.compare_note.setWordWrap(True)
        for w in (t2, self.compare_text, self.compare_note):
            self.compare_card.lay.addWidget(w)
        lay.addWidget(self.compare_card)

        self.reports_card = Card()
        t3 = QLabel("Weekly reports")
        t3.setObjectName("cardTitle")
        self.reports_card.lay.addWidget(t3)
        self.reports_box = QVBoxLayout()
        self.reports_box.setSpacing(T.SPACING[1])
        self.reports_card.lay.addLayout(self.reports_box)
        lay.addWidget(self.reports_card)

    def show_top(self, top, tokens, when, live_ok_note=""):
        """Top consumers: every per-app number is an estimate and is labelled as such."""
        g = self.top_grid
        while g.count():
            w = g.takeAt(0).widget()
            if w:
                w.setParent(None)
                w.deleteLater()
        heads = ("Application", "Live Power (W)", f"Energy {when} (kWh)", f"Cost {when} ({CURRENCY})", "Power Share (%)")
        for c, h in enumerate(heads):
            lb = QLabel(h)
            lb.setObjectName("muted")
            lb.setAlignment((Qt.AlignLeft if c == 0 else Qt.AlignRight) | Qt.AlignBottom)
            lb.setWordWrap(True)
            lb.setMinimumWidth(0)
            g.addWidget(lb, 0, c)

        def add(r, row, sub_prefix="Estimated", split=True):
            icon = AppIcon()
            icon.set(row.icon, row.name, tokens)
            name = QLabel(row.name)
            name.setStyleSheet("font-weight: 600;")
            cpu, gpu = row.cpu_wh, row.gpu_wh
            sub = sub_prefix
            if split and cpu + gpu > 0:
                sub += f" · CPU {round(100 * cpu / (cpu + gpu))}% · GPU {round(100 * gpu / (cpu + gpu))}%"
            subl = QLabel(sub)
            subl.setObjectName("muted")
            subl.setMinimumWidth(0)
            box = QVBoxLayout()
            box.setSpacing(0)
            box.addWidget(name)
            box.addWidget(subl)
            cell = QWidget()
            h = QHBoxLayout(cell)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(T.SPACING[2])
            h.addWidget(icon)
            h.addLayout(box, 1)
            g.addWidget(cell, r, 0)
            for c, text in ((1, fmt_w(row.live_w)), (2, fmt_kwh(row.wh)), (3, fmt_cost(row.cost))):
                lb = QLabel(text)
                lb.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                g.addWidget(lb, r, c)
            sc = QWidget()
            sv = QVBoxLayout(sc)
            sv.setContentsMargins(0, 0, 0, 0)
            sv.setSpacing(3)
            pct = QLabel(f"{row.share * 100:.1f}" if row.share >= 0.001 or row.wh == 0 else "<0.1")
            pct.setAlignment(Qt.AlignRight)
            bar = ShareBar()
            bar.set(row.share, tokens)
            bar.setMinimumWidth(0)
            sv.addWidget(pct)
            sv.addWidget(bar)
            g.addWidget(sc, r, 4)

        r = 1
        if not top.has_data:
            e = QLabel("No per-application data yet. It is collected while the collector runs.")
            e.setObjectName("muted")
            e.setWordWrap(True)
            g.addWidget(e, 1, 0, 1, 5)
            r = 2
        else:
            for row in top.rows:
                add(r, row)
                r += 1
            if top.other:
                add(r, top.other)
                r += 1
            sep = QWidget()
            sep.setFixedHeight(1)
            sep.setStyleSheet(f"background: {tokens.border};")
            g.addWidget(sep, r, 0, 1, 5)
            r += 1
        add(r, top.unattributed, "Estimated remainder", split=False)
        notes = ["Per-app values are estimates: the PSU total is split by each app's measured CPU time (RAPL package power) "
                 "and GPU engine time. Idle, kernel, desktop services and anything outside an application scope "
                 "stay in System & unattributed. Apps are grouped, so nothing is counted twice."]
        if not top.cpu_ok:
            notes.append("CPU power telemetry is unavailable: CPU time is left unattributed.")
        if top.scaled:
            notes.append("Component readings exceeded the PSU total in the latest sample and were scaled down.")
        if live_ok_note:
            notes.append(live_ok_note)
        self.top_note.setText(" ".join(notes))

    def show_view(self, v, tokens, store, unit, source_label):
        set_currency(store.get("currency"))
        d = tokens.dark
        self.chart.set_tokens(tokens)
        self.chart.value_fn = (lambda m: f"{m / 1000:.3f} kWh") if unit == "energy" else (lambda m: f"{m / 1000:.2f} {CURRENCY}")
        pk = {"day": "hour", "week": "day", "month": "day"}[v.period]
        self.chart_title.setText(f"{'Energy' if unit == 'energy' else 'Cost'} by {pk}")
        self.chart.axis_fn = (lambda m: f"{m / 1000:.2f} kWh") if unit == "energy" else (
            lambda m: f"{m / 1000:.2f} {CURRENCY}")

        def head(b):
            k = b.key
            when = (f"{k[0].strftime('%a, %b %-d')}, {k[1]:02d}:00–{k[1]:02d}:59" if isinstance(k, tuple)
                    else k.strftime("%A, %B %-d"))
            i = v.info.get(k)
            lines = [when]
            if not i:
                return lines + ["No data recorded (gap)"]
            lines.append(f"Energy: {fmt_energy_wh(i['wh'])}")
            lines.append("Cost: " + ("unavailable (no tariff)" if i["cost"] is None else fmt_money(i["cost"])))
            cov = min(1.0, i["covered_s"] / i["span_s"]) if i["span_s"] > 0 else 0
            lines.append(f"Source: {source_label} · coverage {round(cov * 100)}%")
            return lines

        self.chart.head_fn = head
        self.chart.y_max = None
        self.chart.axis_every = 3 if v.period == "day" else (1 if v.period == "week" else 5)
        self.chart.set_bars(v.bars)
        present = [q for q in P.QUALITY_ORDER if any(q == s for b in v.bars for s, _ in b.parts)]
        self.legend.setText("&nbsp;&nbsp;".join(
            f'<span style="color:{series_color(q, d)}; font-weight:700;">&#9644;</span> {SERIES_NAME[q]}'
            for q in present) + ("&nbsp;&nbsp;▨ no data" if any(b.nodata for b in v.bars) else ""))

        if not v.has_data:
            for m in (self.m_energy, self.m_cost, self.m_avg, self.m_peak):
                m.set("—")
            self.m_energy.sub.setText("No data for this period")
        else:
            kwh = v.energy_wh / 1000
            self.m_energy.set(f"{kwh:.3f} kWh" if kwh < 0.1 else f"{kwh:.2f} kWh", f"Coverage {round(v.coverage * 100)}%")
            if v.cost is None:
                self.m_cost.set("—", "Unavailable: set a tariff in Settings")
            else:
                sub = ("Some hours have no tariff" if v.cost_partial else
                       ("Unconfirmed tariff" if v.tariff and not v.tariff["confirmed"] else ""))
                if not sub and v.period != "day":
                    from datetime import date as _d
                    days = max(1, (min(v.last, _d.today()) - v.first).days + 1)
                    sub = f"{P.money(v.cost / days)} {CURRENCY} per day on average"
                self.m_cost.set(f"{P.money(v.cost)} {CURRENCY}", sub)
            self.m_avg.set("—" if v.avg_w is None else f"{v.avg_w:.0f} W", "Time-weighted, covered time")
            self.m_peak.set(f"{v.peak_w:.0f} W", "Highest sampled value")
        self.note.setText(v.note)
        self.note.setVisible(bool(v.note))

        lv = v.live
        if lv is None:
            self.live_value.setText("—")
            self.live_sub.setText(f"No reading yet. Source: {source_label}.")
        elif lv["stale"]:
            self.live_value.setText("—")
            self.live_sub.setText(f"No recent reading. Last: {datetime.fromtimestamp(lv['utc_ms'] / 1000):%H:%M:%S}. "
                                  f"Source: {source_label}.")
        else:
            self.live_value.setText(f"{lv['ac_w']:.0f} W")
            kind = P.QUALITY_LABEL.get(lv["quality"], lv["quality"])
            extra = (f" from {lv['dc_w']:.0f} W DC measured at the PSU output (efficiency curve, not verified with a "
                     "wall meter)") if lv["kind"] != "plug_ac" else ""
            self.live_sub.setText(f"{kind}{extra} · {source_label} · updated "
                                  f"{datetime.fromtimestamp(lv['utc_ms'] / 1000):%H:%M:%S}. Live value; "
                                  f"the charts above show the selected period.")
        tf = v.tariff
        self.tariff_line.setText("Tariff: not set. Energy is shown; cost is unavailable." if tf is None else
                                 f"Tariff: {P.money(tf['price_per_kwh'])} {CURRENCY}/kWh (calculated with {tf['price_per_kwh']})"
                                 + (" incl. VAT" if tf["vat_included"] else " excl. VAT")
                                 + f" · {'confirmed' if tf['confirmed'] else 'unconfirmed'} · source: {tf['source'] or 'user'}")

        c = v.compare or {}

        def pct(x):
            return "unavailable" if x is None else f"{x:+.1f}%"

        self.compare_text.setText(f"Energy {pct(c.get('energy'))}   ·   Cost {pct(c.get('cost'))}   ·   "
                                  f"Average power {pct(c.get('avg_w'))}   (vs {c.get('label', 'previous period')})")
        self.compare_note.setText(c.get("note", ""))
        self.compare_note.setVisible(bool(c.get("note")))

        while self.reports_box.count():
            w = self.reports_box.takeAt(0).widget()
            if w:
                w.setParent(None)
                w.deleteLater()
        reps = power_report.list_reports(store)[:6]
        if not reps:
            e = QLabel("No weekly report yet. One is created after local Monday 00:00 for the previous week.")
            e.setObjectName("muted")
            e.setWordWrap(True)
            self.reports_box.addWidget(e)
        for r in reps:
            line = QWidget()
            h = QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            cost = "cost unavailable" if r["cost"] is None else f"{r['cost']} {CURRENCY}"
            h.addWidget(QLabel(f"{r['period_start']} – {r['period_end']}   {r['energy_kwh']:.2f} kWh · {cost}"), 1)
            b = FlatButton("Open")
            b.setAccessibleName(f"Open report {r['period_start']}")
            path = r.get("file")
            b.setEnabled(bool(path and os.path.exists(path)))
            b.clicked.connect(lambda _=False, p=path: QDesktopServices.openUrl(QUrl.fromLocalFile(p)))
            h.addWidget(b)
            self.reports_box.addWidget(line)
