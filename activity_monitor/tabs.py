"""Browser tab labels (optional, off by default). The window title of a browser is the title of its active tab;
only for browsers and only while 'Browser tabs' is on, it is stored in intervals.domain next to the app. No URLs,
page contents or other windows' titles are read."""
import glob
import os
import re
import sqlite3
import time
from collections import namedtuple
from datetime import datetime
from urllib.parse import urlparse

from . import usage
from .model import Row

MAX_LEN = 100
DISPLAY_LEN = 64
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


def top_tabs(store, app, a_ms, b_ms, limit=5, now_ms=None, site_fn=None):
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
    rows = [Row(t, display_name(site_fn(app, t) if site_fn else None, t), ms, usage.share(ms, total), "other", [])
            for t, ms in ranked[:limit]]
    return TabsView(rows, sum(ms for _t, ms in ranked[limit:]), unlabelled, total)


# --- site (domain) shown next to the title -------------------------------------------------------------------
# The window title has no address. At display time the site is looked up, read-only, in the browser's own history on
# this computer (title -> most recent visit -> host). Only the host is used and shown; URLs are never stored here.
_HOME = os.path.expanduser("~")
HISTORY_ROOTS = {
    "chromium": [f"{_HOME}/.config/BraveSoftware/Brave-Browser", f"{_HOME}/.var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser",
                 f"{_HOME}/.config/google-chrome", f"{_HOME}/.config/chromium", f"{_HOME}/.config/vivaldi",
                 f"{_HOME}/.config/microsoft-edge", f"{_HOME}/.config/opera"],
    "firefox": [f"{_HOME}/.mozilla/firefox", f"{_HOME}/.var/app/org.mozilla.firefox/.mozilla/firefox",
                f"{_HOME}/.librewolf", f"{_HOME}/.zen"],
}
_cache = {}          # (app family, title) -> (host or None, looked_up_at)
_RETRY_S = 60        # a title not in the history yet (page just opened) is looked up again after this


def _family(app_id):
    low = (app_id or "").lower()
    if not is_browser(low):
        return None
    return "firefox" if any(k in low for k in ("firefox", "librewolf", "zen", "floorp", "waterfox")) else "chromium"


def _history_files(family, roots):
    for root in roots.get(family, []):
        if family == "chromium":
            yield from glob.glob(os.path.join(root, "*", "History")) + glob.glob(os.path.join(root, "History"))
        else:
            yield from glob.glob(os.path.join(root, "*", "places.sqlite"))


def _host(url):
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else (host or None)


def site_for_title(app_id, title, roots=None):
    """Site (e.g. 'emag.ro') of the most recent visit whose page title equals `title`, or None."""
    fam = _family(app_id)
    if not fam or not title:
        return None
    key, now = (fam, title), time.monotonic()
    hit = _cache.get(key)
    if hit and (hit[0] or now - hit[1] < _RETRY_S):
        return hit[0]
    sql = ("SELECT url FROM urls WHERE title=? ORDER BY last_visit_time DESC LIMIT 1" if fam == "chromium" else
           "SELECT url FROM moz_places WHERE title=? ORDER BY last_visit_date DESC LIMIT 1")
    host = None
    for path in _history_files(fam, roots or HISTORY_ROOTS):
        try:
            con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True, timeout=1)
            try:
                row = con.execute(sql, (title,)).fetchone()
            finally:
                con.close()
        except (sqlite3.Error, OSError):
            continue
        if row and row[0]:
            host = _host(row[0])
            break
    _cache[key] = (host, now)
    return host


def display_name(site, title):
    """'emag.ro \u00b7 Carcase PC Corenia\u2026' (never a long address): site first, title cut to fit."""
    if site:
        head, sep, tail = title.rpartition(" - ")
        flat = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
        if sep and head and flat(tail) and flat(tail) in flat(site):      # '... - eMAG.ro' repeats the site
            title = head
    name = f"{site} \u00b7 {title}" if site else title
    return name if len(name) <= DISPLAY_LEN else name[:DISPLAY_LEN - 1].rstrip() + "\u2026"
