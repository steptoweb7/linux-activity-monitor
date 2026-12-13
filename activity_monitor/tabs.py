"""Browser tab labels (optional, off by default). The window title of a browser is the title of its active tab;
only for browsers and only while 'Browser tabs' is on, it is stored in intervals.domain next to the app. No URLs,
page contents or other windows' titles are read."""
import re
from collections import namedtuple
from datetime import datetime

from . import usage
from .model import Row

MAX_LEN = 100
BROWSER_HINTS = ("brave", "chrome", "chromium", "firefox", "vivaldi", "opera", "msedge", "microsoft-edge", "librewolf",
                 "zen", "floorp", "waterfox", "epiphany", "falkon")   # keep in sync with kwin_script.js
_SUFFIX = re.compile(r"\s+[-–—|]\s+(brave( browser)?|google chrome|chromium|mozilla firefox|firefox|vivaldi|"
                     r"opera|microsoft edge|librewolf|zen browser|floorp|waterfox|epiphany|falkon)\s*$", re.I)
_COUNTER = re.compile(r"^\(\d+\+?\)\s*")
TabsView = namedtuple("TabsView", "rows other_ms unlabelled_ms total_ms")


def is_browser(app_id):
    low = (app_id or "").lower()
    return any(h in low for h in BROWSER_HINTS)


def clean_title(title, app_id=None):
    """Tab title without the browser name suffix and unread counter; None when nothing is left."""
    if not title:
        return None
    t = _SUFFIX.sub("", " ".join(str(title).split()))
    t = _COUNTER.sub("", t).strip()
    return t[:MAX_LEN] or None


def top_tabs(store, app, a_ms, b_ms, limit=5, now_ms=None):
    """Time per tab label of `app` inside [a,b): the `limit` biggest, the rest summed, and time without a label."""
    now_ms = now_ms or int(datetime.now().timestamp() * 1000)
    b_ms = min(b_ms, now_ms)
    per, unlabelled = {}, 0
    for iv in store.intervals_between(a_ms, b_ms):
        if iv.app_id != app:
            continue
        ms = min(iv.end, b_ms) - max(iv.start, a_ms)
        if ms <= 0:
            continue
        if iv.domain:
            per[iv.domain] = per.get(iv.domain, 0) + ms
        else:
            unlabelled += ms
    ranked = usage.ranked(per)
    labelled = sum(per.values())
    total = labelled + unlabelled
    rows = [Row(t, t, ms, usage.share(ms, total), "other", []) for t, ms in ranked[:limit]]
    return TabsView(rows, sum(ms for _t, ms in ranked[limit:]), unlabelled, total)
