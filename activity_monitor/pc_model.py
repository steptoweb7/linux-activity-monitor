"""View-model for 'PC Activity Timeline' (no Qt). Real data only: power history from the systemd journal
(pc_boots/pc_sleeps) layered with the tracker's own state transitions. The partition is exclusive, so a second of
wall time is in exactly one state and nothing is counted twice."""
from bisect import bisect_right
from collections import defaultdict, namedtuple
from datetime import datetime, timedelta

from . import usage
from .model import Bar

STATES = ("active", "idle", "locked", "sleep", "on", "off")      # stacking / legend order
LABEL = {"active": "Active", "idle": "Idle", "locked": "Locked", "sleep": "Asleep", "on": "On, no activity data",
         "off": "Powered off", "nodata": "No data"}
AWAKE = ("active", "idle", "locked", "on")
TRANSITION_STATE = {"ACTIVE": "active", "EXCLUDED": "active", "IDLE": "idle", "DISPLAY_OFF": "idle",
                    "INACTIVE_SESSION": "idle", "LOCKED": "locked", "SUSPENDED": "sleep"}   # others -> "on"
Seg = namedtuple("Seg", "start end state")
Event = namedtuple("Event", "utc_ms kind text detail")
PcView = namedtuple("PcView", "period first last segs totals counts bars events has_data first_data now_state "
                              "running_since tracked_note")


def _boots(store, now_ms):
    try:
        rows = store.con.execute("SELECT boot_id,start_ms,end_ms,end_kind FROM pc_boots ORDER BY start_ms").fetchall()
    except Exception:
        return []
    return [(b, s, e if e is not None else now_ms, k) for b, s, e, k in rows]


def _sleeps(store, boots, now_ms):
    try:
        rows = store.con.execute("SELECT boot_id,start_ms,end_ms,kind FROM pc_sleeps ORDER BY start_ms").fetchall()
    except Exception:
        return []
    ends = {b: e for b, _s, e, _k in boots}
    return [(b, s, e if e is not None else ends.get(b, now_ms), k) for b, s, e, k in rows]


def partition(store, a_ms, b_ms, now_ms=None):
    """Exclusive state segments covering [a, min(b, now)); [] when there is no power history at all."""
    now_ms = now_ms or int(datetime.now().timestamp() * 1000)
    b_ms = min(b_ms, now_ms)
    boots = _boots(store, now_ms)
    if not boots or b_ms <= a_ms:
        return []
    sleeps = _sleeps(store, boots, now_ms)
    try:
        trans = store.con.execute("SELECT utc_ms,state FROM transitions ORDER BY utc_ms,id").fetchall()
        gaps = [(s, e) for s, e, r in store.con.execute("SELECT start_utc_ms,end_utc_ms,reason FROM gaps") if r == "collector-down"]
    except Exception:
        trans, gaps = [], []
    t_times = [t[0] for t in trans]
    first_boot = boots[0][1]
    cuts = {a_ms, b_ms}
    for _b, s, e, _k in boots:
        cuts |= {s, e}
    for _b, s, e, _k in sleeps:
        cuts |= {s, e}
    for g in gaps:
        cuts |= set(g)
    cuts |= set(t_times)
    pts = sorted(c for c in cuts if a_ms <= c <= b_ms)

    def state_at(t):
        if t < first_boot:
            return "nodata"
        win = next((w for w in boots if w[1] <= t < w[2]), None)
        if win is None:
            return "off"
        if any(s <= t < e for _b, s, e, _k in sleeps):
            return "sleep"
        if any(s <= t < e for s, e in gaps):
            return "on"
        i = bisect_right(t_times, t) - 1
        if i < 0 or t_times[i] < win[1]:
            return "on"               # no tracker data since this boot started
        return TRANSITION_STATE.get(trans[i][1], "on")

    segs = []
    for c0, c1 in zip(pts, pts[1:]):
        if c1 <= c0:
            continue
        st = state_at(c0)
        if segs and segs[-1].state == st and segs[-1].end == c0:
            segs[-1] = segs[-1]._replace(end=c1)
        else:
            segs.append(Seg(c0, c1, st))
    return segs


def totals_of(segs):
    out = defaultdict(int)
    for s in segs:
        out[s.state] += s.end - s.start
    return out


def events_between(store, a_ms, b_ms, segs, now_ms):
    boots = _boots(store, now_ms)
    ev = []
    for _b, s, e, kind in boots:
        if a_ms <= s < b_ms:
            ev.append(Event(s, "boot", "Started", "Powered on"))
        if kind != "running" and a_ms <= e < b_ms:
            text, det = {"shutdown": ("Shut down", ""), "restart": ("Restarted", "")}.get(
                kind, ("Powered off unexpectedly", "No shutdown was logged: power loss, crash or forced off"))
            ev.append(Event(e, kind if kind in ("shutdown", "restart") else "unclean", text, det))
    for _b, s, e, kind in _sleeps(store, boots, now_ms):
        if a_ms <= s < b_ms:
            ev.append(Event(s, "sleep", "Went to sleep", kind))
        if a_ms <= e < b_ms:
            ev.append(Event(e, "wake", "Woke up", usage.fmt_duration(e - s) + " asleep"))
    awake = ("active", "idle", "locked")
    for prev, cur in zip(segs, segs[1:]):
        if prev.state in awake and cur.state in awake and prev.state != cur.state:
            text = {"locked": "Screen locked", "idle": "Went idle", "active": "Active again"}[cur.state]
            if prev.state == "locked" and cur.state != "locked":
                text = "Screen unlocked"
            ev.append(Event(cur.start, cur.state, text, ""))
    return sorted(ev, key=lambda e: -e.utc_ms)


def _count(events, kind):
    return sum(1 for e in events if e.kind == kind)


def build(store, period, anchor, now_ms=None):
    now_ms = now_ms or int(datetime.now().timestamp() * 1000)
    today = datetime.fromtimestamp(now_ms / 1000).astimezone().date()
    first, last = usage.period_range(period, anchor)
    a, b = usage.range_ms(first, last)
    segs = partition(store, a, b, now_ms)
    boots = _boots(store, now_ms)
    first_boot = boots[0][1] if boots else None
    first_date = datetime.fromtimestamp(first_boot / 1000).astimezone().date() if first_boot else None
    totals = dict(totals_of(segs))
    events = events_between(store, a, min(b, now_ms), segs, now_ms)
    counts = dict(boots=_count(events, "boot"), restarts=_count(events, "restart"), shutdowns=_count(events, "shutdown"),
                  unclean=_count(events, "unclean"), sleeps=_count(events, "sleep"))
    c_first, c_last = (first, last) if period != "day" else usage.period_range("week", anchor)
    bars = []
    if period != "day":
        d = first
        while d <= last:
            da, db = usage.range_ms(d, d)
            dsegs = [Seg(max(s.start, da), min(s.end, db), s.state) for s in segs if s.start < db and s.end > da]
            tot = totals_of(dsegs)
            parts = [(st, tot[st]) for st in STATES if tot.get(st)]
            future = d > today
            bars.append(Bar(d, d.strftime("%a")[0] if period == "week" else str(d.day), sum(tot.values()), parts, future,
                            (first_date is None or d < first_date) and not future))
            d += timedelta(days=1)
    cur = next((bt for bt in boots if bt[3] == "running"), None)
    now_state = segs[-1].state if segs and segs[-1].end >= now_ms - 1000 else None
    tracked_awake = sum(totals.get(k, 0) for k in AWAKE)
    note = ""
    if totals.get("on", 0) > 60_000 and tracked_awake:
        note = (f"Activity states (active, idle, locked) exist only while the collector ran; "
                f"{usage.fmt_duration(totals['on'])} of awake time has no activity data.")
    return PcView(period, first, last, segs, totals, counts, bars, events, bool(segs), first_date, now_state,
                  cur[1] if cur else None, note)
