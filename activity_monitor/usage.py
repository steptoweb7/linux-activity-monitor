"""Calendar-aware aggregation of intervals. Pure functions, no Qt."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta

HOUR_MS = 3600_000


def fmt_duration(ms):
    """Always hours and minutes, minutes zero-padded: '10h 20m', '6h 05m', '2h 00m', '0h 45m'. '<1m' under a minute."""
    s = ms / 1000
    if s <= 0:
        return "0h 00m"
    if s < 60:
        return "<1m"
    h, m = divmod(int(round(s / 60)), 60)
    return f"{h}h {m:02d}m"


def local_midnight_ms(d):
    """UTC ms of local midnight starting date d (DST-aware: days can be 23/25 h long)."""
    return int(datetime.combine(d, time.min).astimezone().timestamp() * 1000)


def period_range(period, anchor):
    """Calendar range for 'day' | 'week' (Monday start) | 'month' -> (first_date, last_date_inclusive)."""
    if period == "day":
        return anchor, anchor
    if period == "week":
        first = anchor - timedelta(days=anchor.weekday())
        return first, first + timedelta(days=6)
    first = anchor.replace(day=1)
    nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first, nxt - timedelta(days=1)


def range_ms(first, last):
    return local_midnight_ms(first), local_midnight_ms(last + timedelta(days=1))


def _local(ms):
    return datetime.fromtimestamp(ms / 1000).astimezone()


def hour_pieces(start_ms, end_ms):
    """Split [start,end) at local hour boundaries -> (local_date, hour, utc_offset_s, piece_ms).
    The offset keeps the repeated hour of a DST fall-back day distinct."""
    t = start_ms
    while t < end_ms:
        loc = _local(t)
        into = (loc.minute * 60 + loc.second) * 1000 + loc.microsecond // 1000
        nxt = min(t - into + HOUR_MS, end_ms)
        yield loc.date(), loc.hour, int(loc.utcoffset().total_seconds()), nxt - t
        t = nxt


class Totals:
    def __init__(self):
        self.total = 0
        self.per_app = defaultdict(int)
        self.per_category = defaultdict(int)
        self.per_day = defaultdict(lambda: defaultdict(int))      # date -> category -> ms
        self.per_hour = defaultdict(lambda: defaultdict(int))     # (date,hour,offset) -> category -> ms
        self.app_hour = defaultdict(lambda: defaultdict(int))     # (date,hour,offset) -> app -> ms
        self.app_category = {}

    def day_total(self, d):
        return sum(self.per_day.get(d, {}).values())


def aggregate(intervals, a_ms, b_ms, app_filter=None, day_filter=None):
    """Clip intervals to [a,b) and bucket them.  day_filter (date) restricts to one local day."""
    out = Totals()
    for iv in intervals:
        if app_filter and iv.app_id != app_filter:
            continue
        s, e = max(iv.start, a_ms), min(iv.end, b_ms)
        if e <= s:
            continue
        for d, h, off, ms in hour_pieces(s, e):
            if day_filter and d != day_filter:
                continue
            out.total += ms
            out.per_app[iv.app_id] += ms
            out.per_category[iv.category_id] += ms
            out.app_category[iv.app_id] = iv.category_id
            out.per_day[d][iv.category_id] += ms
            out.per_hour[(d, h, off)][iv.category_id] += ms
            out.app_hour[(d, h, off)][iv.app_id] += ms
    return out


def elapsed_days(first, last, today, tracked_from=None):
    """Calendar days of [first,last] that have started and (if known) that tracking covered,
    zero-use days included. At least 1 so averages never divide by zero."""
    start = max(first, tracked_from) if tracked_from else first
    end = min(last, today)
    return max((end - start).days + 1, 1)


def ranked(mapping, names=None):
    """Descending by duration, stable tie-break by display name."""
    names = names or {}
    return sorted(mapping.items(), key=lambda kv: (-kv[1], str(names.get(kv[0], kv[0])).lower()))


def share(part, total):
    return part / total if total > 0 else None  # None -> shown as a dash, not 0%
