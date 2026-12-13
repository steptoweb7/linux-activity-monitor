"""Weekly Productivity report: after local Monday 00:00 for the previous Mon-Sun week; catch-up at startup; one per week."""
import json
import os
from datetime import date, datetime, timedelta
from html import escape

from . import prod_model as M
from . import theme as T
from . import usage
from .categories import Categories


def last_complete_monday(today):
    return today - timedelta(days=today.weekday()) - timedelta(days=7)


def build_payload(store, monday, now_ms=None):
    v = M.build(store, "week", monday, now_ms)
    best_day = None
    d = v.first
    per_day = []
    while d <= v.last:
        dv = M.build(store, "day", d, now_ms, with_compare=False)
        per_day.append((d, dv.ms.get("productive", 0), dv.score, dv.total))
        d += timedelta(days=1)
    if any(x[1] > 0 for x in per_day):
        best_day = max(per_day, key=lambda x: x[1])
    c = v.compare or {}
    return {"period_start": v.first.isoformat(), "period_end": v.last.isoformat(), "score": v.score,
            "tracked_ms": v.total, "productive_ms": v.ms.get("productive", 0), "neutral_ms": v.ms.get("neutral", 0),
            "distracting_ms": v.ms.get("distracting", 0),
            "avg_daily_productive_ms": v.ms.get("productive", 0) // max(1, v.avg_days),
            "best_day": None if not best_day else {"date": best_day[0].isoformat(), "productive_ms": best_day[1]},
            "best_hours": [h for h, _ in v.best_hours], "goals": v.goals,
            "top_categories": [(Categories.name(c), ms, cl) for c, ms, cl in v.cats[:5]], "compare": c}


def render_html(p):
    t = T.LIGHT
    c = p["compare"] or {}
    f = usage.fmt_duration
    g = p["goals"]
    def pts(x):
        return "Unavailable" if x is None else f"{x:+d} points"
    def pct(x):
        return "Unavailable" if x is None else f"{x:+.1f}%"
    rows = [("Productivity score", "Unavailable (no tracked activity)" if p["score"] is None else f"{p['score']} / 100"),
            ("Tracked active time", f(p["tracked_ms"])), ("Productive", f(p["productive_ms"])),
            ("Neutral", f(p["neutral_ms"])), ("Distracting", f(p["distracting_ms"])),
            ("Average productive time per day", f(p["avg_daily_productive_ms"])),
            ("Most productive day", "Unavailable" if not p["best_day"] else
             f"{p['best_day']['date']} ({f(p['best_day']['productive_ms'])})"),
            ("Most productive hours", ", ".join(f"{h:02d}:00" for h in p["best_hours"]) or "Unavailable"),
            (f"Goal: at least {g['productive_min']} min productive", f"met on {g['productive_met']} of {g['days']} days"),
            (f"Goal: at most {g['distracting_min']} min distracting", f"kept on {g['distracting_ok']} of {g['days']} days"),
            (f"vs {c.get('label', 'last week')}: score", pts(c.get("score"))),
            (f"vs {c.get('label', 'last week')}: productive time", pct(c.get("productive")))]
    body = "".join(f"<tr><td>{escape(k)}</td><td>{escape(v)}</td></tr>" for k, v in rows)
    return f"""<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>Productivity report {p['period_start']}</title>
<style>body{{font-family:'Noto Sans',sans-serif;background:{t.window};color:{t.text};margin:0;padding:32px}}
.card{{background:{t.card};border:1px solid {t.border};border-radius:12px;padding:24px;max-width:720px;margin:auto}}
h1{{font-size:28px;margin:0 0 4px}}p{{color:{t.muted};margin:4px 0 16px}}table{{width:100%;border-collapse:collapse}}
td{{padding:10px 0;border-top:1px solid {t.border};font-size:14px}}td:last-child{{text-align:right;font-weight:600}}</style>
<div class="card"><h1>Productivity Insights</h1><p>Week {p['period_start']} to {p['period_end']} (Monday–Sunday)</p>
<table>{body}</table><p>{escape(c.get('note', ''))}</p>
<p>Score = 100 x (productive + 0.5 x neutral) / tracked active time, using your category settings. All data stays on this computer.</p></div></html>"""


def generate(store, monday, reports_dir, now_ms=None, manual=False):
    key = monday.isoformat()
    row = store.con.execute("SELECT MAX(revision) FROM prod_reports WHERE period_start=?", (key,)).fetchone()
    if row[0] and not manual:
        return None
    rev = (row[0] or 0) + 1
    payload = build_payload(store, monday, now_ms)
    os.makedirs(reports_dir, mode=0o700, exist_ok=True)
    path = os.path.join(reports_dir, f"productivity-{key}" + (f"-r{rev}" if rev > 1 else "") + ".html")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(render_html(payload))
    payload["file"] = path
    store.con.execute("INSERT INTO prod_reports(period_start,period_end,generated_at,revision,payload) VALUES(?,?,?,?,?)",
                      (key, payload["period_end"], now_ms or int(datetime.now().timestamp() * 1000), rev, json.dumps(payload)))
    return payload


def ensure_reports(store, reports_dir, today=None, now_ms=None, max_weeks=12):
    today = today or date.today()
    fd = store.first_data_ms()
    if not fd:
        return []
    fm = datetime.fromtimestamp(fd / 1000).astimezone().date()
    fm -= timedelta(days=fm.weekday())
    m, out = last_complete_monday(today), []
    for _ in range(max_weeks):
        if m < fm:
            break
        a, b = usage.range_ms(m, m + timedelta(days=6))
        if store.intervals_between(a, b, include_open=False):
            p = generate(store, m, reports_dir, now_ms)
            if p:
                out.append(p)
        m -= timedelta(days=7)
    return out


def list_reports(store):
    try:
        rows = store.con.execute("SELECT period_start,revision,payload FROM prod_reports "
                                 "ORDER BY period_start DESC, revision DESC").fetchall()
    except Exception:
        return []
    seen, out = set(), []
    for ps, _rev, payload in rows:
        if ps not in seen:
            seen.add(ps)
            out.append(json.loads(payload))
    return out
