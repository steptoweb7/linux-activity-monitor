"""View-model for the dashboard: everything the UI shows, computed from real intervals (no Qt)."""
from collections import namedtuple
from datetime import datetime, timedelta, timezone

from . import usage
from .categories import Categories

Row = namedtuple("Row", "key name ms share category children")           # children: list[Row]
Segment = namedtuple("Segment", "start end app_id name ms")
Bar = namedtuple("Bar", "key label ms parts future nodata")               # parts: [(category, ms)]
View = namedtuple("View", "period first last total daily_avg avg_days rows categories ctx_bars hour_bars "
                          "selected_day coverage_note first_data has_data")


def _bar_parts(cat_ms):
    return sorted(cat_ms.items(), key=lambda kv: (-kv[1], kv[0]))


def build(store, period, anchor, app_filter=None, selected_day=None, now_ms=None, search=""):
    """period: 'day'|'week'|'month'. selected_day narrows the lists to one bar of the chart."""
    now_ms = now_ms or int(datetime.now().timestamp() * 1000)
    today = datetime.fromtimestamp(now_ms / 1000).astimezone().date()
    apps = store.apps()
    names = {k: v["name"] for k, v in apps.items()}
    first, last = usage.period_range(period, anchor)
    a, b = usage.range_ms(first, last)
    b_eff = min(b, now_ms)                               # the current day ends at now
    day = selected_day if selected_day and first <= selected_day <= last else (anchor if period == "day" else None)

    # one pass over the context range feeds the daily bars and the Active usage card
    c_first, c_last = usage.period_range("month" if period == "month" else "week", anchor)
    ca, cb = usage.range_ms(c_first, c_last)
    ivs = store.intervals_between(ca, min(cb, now_ms))
    ctx = usage.aggregate(ivs, ca, min(cb, now_ms), app_filter)
    first_data = store.first_data_ms()
    first_date = datetime.fromtimestamp(first_data / 1000).astimezone().date() if first_data else None

    def bar(d, label):
        future = d > today
        nodata = (first_date is None or d < first_date) and not future
        cats = ctx.per_day.get(d, {})
        return Bar(d, label, sum(cats.values()), _bar_parts(cats), future, nodata)

    ctx_bars, d = [], c_first
    while d <= c_last:
        ctx_bars.append(bar(d, d.strftime("%a")[0] if period != "month" else str(d.day)))
        d += timedelta(days=1)

    main = usage.aggregate(ivs if (a >= ca and b <= cb) else store.intervals_between(a, b_eff),
                           a, b_eff, app_filter, day)
    total = main.total
    tracked_from = first_date
    avg_days = 1 if day else usage.elapsed_days(first, last, today, tracked_from)
    daily_avg = total // avg_days if avg_days else 0

    q = search.strip().lower()
    rows = []
    for app, ms in usage.ranked(main.per_app, names):
        name = names.get(app, app)
        if q and q not in name.lower():
            continue
        rows.append(Row(app, name, ms, usage.share(ms, total), main.app_category.get(app, "other"), []))

    cats = []
    for cid, ms in usage.ranked(main.per_category, {c: Categories.name(c) for c in main.per_category}):
        members = [r for r in rows if r.category == cid]
        cats.append(Row(cid, Categories.name(cid), ms, usage.share(ms, total), cid,
                        [Row(r.key, r.name, r.ms, usage.share(r.ms, ms), cid, []) for r in members]))

    # hourly chart of the selected day (future hours stay empty)
    hour_bars = []
    hday = day or (anchor if period == "day" else None)
    if hday:
        ha, hb = usage.range_ms(hday, hday)
        hour_ag = usage.aggregate(store.intervals_between(ha, min(hb, now_ms)), ha, min(hb, now_ms), app_filter)
        for key in _hour_keys(ha, hb):
            cat_ms = hour_ag.per_hour.get(key, {})
            d_, h_, off_ = key
            hour_bars.append(Bar(key, f"{h_:02d}", sum(cat_ms.values()), _bar_parts(cat_ms),
                                 _utc_ms(datetime(d_.year, d_.month, d_.day, h_), off_) >= now_ms, False))

    # partial coverage: time inside the range when the collector was not running / sleeping unknown
    gaps = [(max(gs, a), min(ge, b_eff)) for gs, ge, reason in store.gaps_between(a, b_eff)
            if reason in ("collector-down", "stall", "clock-jump")]
    from . import pc_model                     # imported here: pc_model itself imports this module
    awake = [(sg.start, sg.end) for sg in pc_model.partition(store, a, b_eff, now_ms) if sg.state in pc_model.AWAKE]
    if awake:                                  # a PC that was off or asleep is not a tracking failure
        gap_ms = sum(max(0, min(ge, ae) - max(gs, as_)) for gs, ge in gaps for as_, ae in awake)
    else:                                      # no power history: keep every gap
        gap_ms = sum(max(0, ge - gs) for gs, ge in gaps)
    note = ""
    if gap_ms >= 60_000:
        note = f"Tracking was unavailable for {usage.fmt_duration(gap_ms)} in this period."

    return View(period, first, last, total, daily_avg, avg_days, rows, cats, ctx_bars, hour_bars, day, note,
                first_date, total > 0)


def _hour_keys(a_ms, b_ms):
    out, seen = [], set()
    for d, h, off, _ in usage.hour_pieces(a_ms, b_ms):
        if (d, h, off) not in seen:
            seen.add((d, h, off))
            out.append((d, h, off))
    return out


def _utc_ms(naive, off):
    """UTC ms of a naive local wall time that has utc offset `off` seconds (keeps DST repeats distinct)."""
    return int(naive.replace(tzinfo=timezone(timedelta(seconds=off))).timestamp() * 1000)


def timeline(store, day, now_ms=None, app_filter=None, merge_gap_ms=10_000):
    """Chronological segments of one local day; consecutive same-app pieces are merged."""
    now_ms = now_ms or int(datetime.now().timestamp() * 1000)
    a, b = usage.range_ms(day, day)
    b = min(b, now_ms)
    names = {k: v["name"] for k, v in store.apps().items()}
    segs = []
    for iv in store.intervals_between(a, b):
        if app_filter and iv.app_id != app_filter:
            continue
        s, e = max(iv.start, a), min(iv.end, b)
        if e <= s:
            continue
        if segs and segs[-1].app_id == iv.app_id and s - segs[-1].end <= merge_gap_ms:
            p = segs[-1]
            segs[-1] = p._replace(end=e, ms=p.ms + (e - s))
        else:
            segs.append(Segment(s, e, iv.app_id, names.get(iv.app_id, iv.app_id), e - s))
    return segs
