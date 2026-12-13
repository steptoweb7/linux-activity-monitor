"""View-model for 'Productivity Insights' (no Qt). Inputs are the tracked ACTIVE intervals only, so idle, locked and
sleeping time never counts. Each category belongs to exactly one class, so no time is counted twice.
Score = 100 x (productive + 0.5 x neutral) / total active time."""
from collections import defaultdict, namedtuple
from datetime import datetime, timedelta

from . import usage
from .categories import Categories
from .model import Bar

CLASSES = ("productive", "neutral", "distracting")
CLASS_LABEL = {"productive": "Productive", "neutral": "Neutral", "distracting": "Distracting"}
DEFAULT_CLASSES = {"dev": "productive", "ai": "productive", "browser": "neutral", "other": "neutral",
                   "games": "distracting", "media": "distracting", "social": "distracting"}
NEUTRAL_WEIGHT = 0.5
ProdView = namedtuple("ProdView", "period first last total ms score cats bars hours best_hours goals compare has_data "
                                  "first_data avg_days")


def class_map(store):
    m = dict(DEFAULT_CLASSES)
    try:
        m.update({k: v for k, v in (store.get("prod_classes") or {}).items() if v in CLASSES})
    except Exception:
        pass
    return m


def score_of(ms):
    tot = sum(ms.values())
    return None if tot <= 0 else round(100 * (ms.get("productive", 0) + NEUTRAL_WEIGHT * ms.get("neutral", 0)) / tot)


def _classify(per_category, cmap):
    out = defaultdict(int)
    for cat, v in per_category.items():
        out[cmap.get(cat, "neutral")] += v
    return out


def _ranges(first, last, now_ms):
    a, b = usage.range_ms(first, last)
    return a, b, min(b, now_ms)


def _goals(store, per_day, first, last, today, cmap):
    gp = int(store.get("prod_goal_productive_min") or 0)
    gd = int(store.get("prod_goal_distracting_min") or 0)
    days = pm = dm = 0
    d = first
    while d <= min(last, today):
        cl = _classify(per_day.get(d, {}), cmap)
        if sum(cl.values()) > 0:
            days += 1
            pm += gp > 0 and cl.get("productive", 0) >= gp * 60_000
            dm += gd > 0 and cl.get("distracting", 0) <= gd * 60_000
        d += timedelta(days=1)
    return dict(productive_min=gp, distracting_min=gd, days=days, productive_met=int(pm), distracting_ok=int(dm),
                in_progress=first <= today <= last)


def build(store, period, anchor, now_ms=None, with_compare=True):
    now_ms = now_ms or int(datetime.now().timestamp() * 1000)
    today = datetime.fromtimestamp(now_ms / 1000).astimezone().date()
    cmap = class_map(store)
    first, last = usage.period_range(period, anchor)
    a, b, b_eff = _ranges(first, last, now_ms)
    ag = usage.aggregate(store.intervals_between(a, b_eff), a, b_eff)
    ms = dict(_classify(ag.per_category, cmap))
    total = ag.total
    fd = store.first_data_ms()
    first_date = datetime.fromtimestamp(fd / 1000).astimezone().date() if fd else None

    cats = sorted(((c, v, cmap.get(c, "neutral")) for c, v in ag.per_category.items()), key=lambda x: (-x[1], x[0]))
    bars = []
    if period != "day":
        d = first
        while d <= last:
            cl = _classify(ag.per_day.get(d, {}), cmap)
            parts = [(k, cl[k]) for k in CLASSES if cl.get(k)]
            future = d > today
            bars.append(Bar(d, d.strftime("%a")[0] if period == "week" else str(d.day), sum(cl.values()), parts, future,
                            (first_date is None or d < first_date) and not future))
            d += timedelta(days=1)
    hour_ms = [defaultdict(int) for _ in range(24)]          # hour-of-day -> class -> ms
    for (d, h, _off), per_cat in ag.per_hour.items():
        for k, v in _classify(per_cat, cmap).items():
            hour_ms[h][k] += v
    hours = [Bar(h, f"{h:02d}", sum(hour_ms[h].values()), [(k, hour_ms[h][k]) for k in CLASSES if hour_ms[h].get(k)],
                 False, False) for h in range(24)]
    best = sorted((h for h in range(24) if hour_ms[h].get("productive")), key=lambda h: (-hour_ms[h]["productive"], h))[:3]
    avg_days = 1 if period == "day" else usage.elapsed_days(first, last, today, first_date)
    v = ProdView(period, first, last, total, ms, score_of(ms), cats, bars, hours, [(h, hour_ms[h]["productive"]) for h in best],
                 _goals(store, ag.per_day, first, last, today, cmap), None, total > 0, first_date, avg_days)
    if with_compare:
        v = v._replace(compare=_compare(store, v, anchor, now_ms, today))
    return v


def _compare(store, v, anchor, now_ms, today):
    step = {"day": timedelta(days=1), "week": timedelta(days=7)}.get(v.period)
    if step:
        prev_anchor = anchor - step
    else:
        prev_anchor = v.first - timedelta(days=1)
    label = {"day": "yesterday", "week": "last week", "month": "last month"}[v.period]
    p = build(store, v.period, prev_anchor, now_ms, with_compare=False)
    out = dict(label=label, score=None, productive=None, note="")
    if not p.has_data or not v.has_data:
        out["note"] = f"No tracked activity for {label if not p.has_data else 'this period'}: comparison unavailable."
        return out
    if v.score is not None and p.score is not None:
        out["score"] = v.score - p.score                       # points
    cur_avg = v.ms.get("productive", 0) / v.avg_days
    prev_avg = p.ms.get("productive", 0) / max(1, p.avg_days)
    if v.period == "day":
        if v.first >= today:
            out["note"] = f"Today is not finished: only the score is compared with {label}."
        elif prev_avg > 0:
            out["productive"] = 100 * (cur_avg - prev_avg) / prev_avg
    elif prev_avg > 0:
        out["productive"] = 100 * (cur_avg - prev_avg) / prev_avg
        if v.first <= today <= v.last:
            out["note"] = f"This {v.period} is not finished: productive time is compared as a daily average."
    return out
