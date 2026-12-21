"""PC uptime for the Overview page (no Qt). Uptime = time the PC was powered on and awake: idle and a locked screen
count, shutdown/off and sleep/hibernate do not. It is derived from the persisted power history (pc_boots/pc_sleeps,
imported from the systemd journal), so it survives restarts and covers every earlier day."""
from collections import namedtuple
from datetime import datetime, timedelta

from . import pc_model, usage
from .model import Bar

UptimeView = namedtuple("UptimeView", "period first last total daily_avg avg_days bars has_data first_date live locked")


def _now(now_ms):
    return now_ms or int(datetime.now().timestamp() * 1000)


def current_ms(store, now_ms=None):
    """Awake time since the running boot started (sleep excluded); None when no boot is currently running."""
    now_ms = _now(now_ms)
    boots = pc_model._boots(store, now_ms)
    cur = next((b for b in boots if b[3] == "running"), None)
    if cur is None:
        return None
    start = cur[1]
    asleep = sum(max(0, min(e, now_ms) - max(s, start)) for b, s, e, _k in pc_model._sleeps(store, boots, now_ms) if b == cur[0])
    return max(0, now_ms - start - asleep)


def build(store, period, anchor, now_ms=None):
    now_ms = _now(now_ms)
    today = datetime.fromtimestamp(now_ms / 1000).astimezone().date()
    first, last = usage.period_range(period, anchor)
    a, b = usage.range_ms(first, last)
    segs = pc_model.partition(store, a, b, now_ms)
    boots = pc_model._boots(store, now_ms)
    first_date = datetime.fromtimestamp(boots[0][1] / 1000).astimezone().date() if boots else None

    def awake(lo, hi):
        return sum(min(s.end, hi) - max(s.start, lo) for s in segs
                   if s.state in pc_model.AWAKE and s.start < hi and s.end > lo)

    total = awake(a, b)
    locked = sum(min(s.end, b) - max(s.start, a) for s in segs if s.state == "locked")   # inside the total
    bars = []
    if period != "day":
        d = first
        while d <= last:
            da, db = usage.range_ms(d, d)
            ms = awake(da, db)
            future = d > today
            bars.append(Bar(d, d.strftime("%a")[0] if period == "week" else str(d.day), ms,
                            [("up", ms)] if ms else [], future, (first_date is None or d < first_date) and not future))
            d += timedelta(days=1)
    days = 1 if period == "day" else usage.elapsed_days(first, last, today, first_date)
    live = first <= today <= last and any(bt[3] == "running" for bt in boots)   # today's total is still growing
    return UptimeView(period, first, last, total, total // days, days, bars, bool(segs), first_date, live, locked)
