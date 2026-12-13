"""Weekly Power report: after local Monday 00:00 for the previous Monday-Sunday week; catch-up on startup."""
import json
import os
from datetime import date, datetime, timedelta
from html import escape

from . import power as P
from . import power_model as M
from . import theme as T
from . import usage


def week_key(monday):
    return monday.isoformat()


def last_complete_monday(today):
    return today - timedelta(days=today.weekday()) - timedelta(days=7)


def build_payload(store, monday, now_ms=None, calibration=1.0):
    v = M.build(store, "week", monday, now_ms=now_ms, calibration=calibration)
    first, last = v.first, v.last
    days = []
    d = first
    while d <= last:
        a, b = usage.range_ms(d, d)
        t = M.totals(store, a, b)
        days.append((d, t["energy_wh"]))
        d += timedelta(days=1)
    best = max(days, key=lambda x: x[1]) if any(x[1] > 0 for x in days) else None
    c = v.compare or {}
    return {
        "period_start": first.isoformat(), "period_end": last.isoformat(),
        "energy_kwh": round(v.energy_wh / 1000, 3),
        "currency": store.get("currency") or "USD",
        "cost": None if v.cost is None else str(P.money(v.cost)), "cost_partial": v.cost_partial,
        "avg_daily_kwh": round(v.energy_wh / 1000 / 7, 3),
        "avg_w": None if v.avg_w is None else round(v.avg_w, 1),
        "peak_w_sampled": round(v.peak_w, 1),
        "highest_day": None if best is None else {"date": best[0].isoformat(), "kwh": round(best[1] / 1000, 3)},
        "coverage": round(v.coverage, 3),
        "source_quality": None if v.quality is None else P.QUALITY_LABEL[v.quality],
        "compare": c,
        "tariff": None if v.tariff is None else {"price_per_kwh": v.tariff["price_per_kwh"], "confirmed": bool(v.tariff["confirmed"]),
                                                  "source": v.tariff["source"]},
    }


def _fmt(x, unit, nd=2, dash="Unavailable"):
    return dash if x is None else f"{x:.{nd}f} {unit}"


def render_html(p):
    t = T.LIGHT
    c = p["compare"] or {}
    def pct(x):
        return "Unavailable" if x is None else f"{x:+.1f}%"
    rows = [
        ("Energy", _fmt(p["energy_kwh"], "kWh", 2)),
        ("Electricity cost", "Unavailable (no tariff set)" if p["cost"] is None else f"{p['cost']} {p.get('currency', 'USD')}"
         + (" (partial: some hours have no tariff)" if p["cost_partial"] else "")
         + ("" if (p["tariff"] or {}).get("confirmed", True) else " — unconfirmed tariff")),
        ("Average daily energy", _fmt(p["avg_daily_kwh"], "kWh", 2)),
        ("Average power (time-weighted, covered intervals)", _fmt(p["avg_w"], "W", 0)),
        ("Peak power (sampled)", _fmt(p["peak_w_sampled"], "W", 0)),
        ("Highest-consumption day", "Unavailable" if not p["highest_day"] else
         f"{p['highest_day']['date']} ({p['highest_day']['kwh']:.2f} kWh)"),
        ("Coverage", f"{round(p['coverage'] * 100)}%"),
        ("Source quality", p["source_quality"] or "Unavailable"),
        (f"vs {c.get('label', 'previous week')}: energy", pct(c.get("energy"))),
        (f"vs {c.get('label', 'previous week')}: cost", pct(c.get("cost"))),
        (f"vs {c.get('label', 'previous week')}: average power", pct(c.get("avg_w"))),
    ]
    body = "".join(f"<tr><td>{escape(k)}</td><td>{escape(v)}</td></tr>" for k, v in rows)
    note = escape(c.get("note", ""))
    return f"""<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>Power report {p['period_start']}</title>
<style>body{{font-family:'Noto Sans',sans-serif;background:{t.window};color:{t.text};margin:0;padding:32px}}
.card{{background:{t.card};border:1px solid {t.border};border-radius:12px;padding:24px;max-width:720px;margin:auto}}
h1{{font-size:28px;margin:0 0 4px}}p{{color:{t.muted};margin:4px 0 16px}}table{{width:100%;border-collapse:collapse}}
td{{padding:10px 0;border-top:1px solid {t.border};font-size:14px}}td:last-child{{text-align:right;font-weight:600}}</style>
<div class="card"><h1>Power Usage &amp; Cost</h1><p>Week {p['period_start']} to {p['period_end']} (Monday–Sunday)</p>
<table>{body}</table><p>{note}</p>
<p>Energy is measured at the PSU and converted to estimated AC with a reference efficiency curve; it covers the PC only.
All data stays on this computer.</p></div></html>"""


def generate(store, monday, reports_dir, now_ms=None, calibration=1.0, manual=False):
    """Idempotent per period: a second automatic run is a no-op; manual regeneration adds a revision."""
    key = week_key(monday)
    con = store.con
    row = con.execute("SELECT MAX(revision) FROM power_reports WHERE period_start=?", (key,)).fetchone()
    if row[0] and not manual:
        return None
    rev = (row[0] or 0) + 1
    payload = build_payload(store, monday, now_ms, calibration)
    os.makedirs(reports_dir, mode=0o700, exist_ok=True)
    path = os.path.join(reports_dir, f"power-{key}" + (f"-r{rev}" if rev > 1 else "") + ".html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_html(payload))
    payload["file"] = path
    con.execute("INSERT INTO power_reports(period_start,period_end,generated_at,revision,payload) VALUES(?,?,?,?,?)",
                (key, payload["period_end"], now_ms or int(datetime.now().timestamp() * 1000), rev, json.dumps(payload)))
    return payload


def ensure_reports(store, reports_dir, today=None, now_ms=None, calibration=1.0, max_weeks=12):
    """Catch-up: every complete week with data and no report yet (one report per week)."""
    today = today or date.today()
    fp = M.first_power_ms(store)
    if not fp:
        return []
    first_monday = datetime.fromtimestamp(fp / 1000).astimezone().date()
    first_monday -= timedelta(days=first_monday.weekday())
    m, out = last_complete_monday(today), []
    for _ in range(max_weeks):
        if m < first_monday:
            break
        a, b = usage.range_ms(m, m + timedelta(days=6))
        if M.totals(store, a, b)["covered_s"] > 0:
            p = generate(store, m, reports_dir, now_ms, calibration)
            if p:
                out.append(p)
        m -= timedelta(days=7)
    return out


def list_reports(store):
    try:
        rows = store.con.execute("SELECT period_start,revision,payload FROM power_reports "
                                 "ORDER BY period_start DESC, revision DESC").fetchall()
    except Exception:
        return []
    seen, out = set(), []
    for ps, rev, payload in rows:
        if ps in seen:
            continue
        seen.add(ps)
        out.append(json.loads(payload))
    return out
