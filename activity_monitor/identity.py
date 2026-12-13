"""Stable application identity from window class / desktop file name."""
import os
import re
from collections import namedtuple

Identity = namedtuple("Identity", "app_id name desktop_id icon")

ALIASES = {}  # lower-case window id -> canonical id, for apps that report several ids


def load_user_aliases():
    """Optional $XDG_CONFIG_HOME/activity-monitor/aliases.json: {"other.id": "canonical.id"}. Lets the user merge an
    app that shows up under two ids (window class vs desktop file) so its time and energy are counted once."""
    import json
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    try:
        with open(os.path.join(base, "activity-monitor", "aliases.json"), encoding="utf-8") as f:
            for k, v in json.load(f).items():
                if isinstance(k, str) and isinstance(v, str) and k and v:
                    ALIASES[k.lower()] = v
    except (OSError, ValueError, AttributeError):
        pass
SHELL = ("plasmashell", "krunner", "org.kde.krunner", "kwin", "kscreenlocker", "ksmserver",
         "xwaylandvideobridge", "org.freedesktop.impl.portal", "polkit-kde-authentication-agent")
TRACKER_SELF = ("activity-monitor", "activitymonitor", "activity_monitor")

_DESKTOP_DIRS = [
    os.path.expanduser("~/.local/share/applications"),
    "/usr/share/applications",
    "/var/lib/flatpak/exports/share/applications",
    os.path.expanduser("~/.local/share/flatpak/exports/share/applications"),
]


def lookup_desktop(key):
    """(name, icon) from the .desktop file of `key`, or None."""
    for d in _DESKTOP_DIRS:
        for cand in (key, key.lower()):
            path = os.path.join(d, cand + ".desktop")
            if not os.path.exists(path):
                continue
            name = icon = ""
            in_entry = False
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("["):
                            in_entry = line == "[Desktop Entry]"
                        elif in_entry and line.startswith("Name=") and not name:
                            name = line[5:]
                        elif in_entry and line.startswith("Icon=") and not icon:
                            icon = line[5:]
            except OSError:
                continue
            if name:
                return name, icon
    return None


def steam_game_name(app_id):
    """Game name from a Steam appmanifest, or None."""
    roots = [os.path.expanduser(p) for p in ("~/.local/share/Steam", "~/.steam/steam")]
    libs = []
    for root in roots:
        vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
        libs.append(os.path.join(root, "steamapps"))
        try:
            with open(vdf, encoding="utf-8", errors="replace") as f:
                libs += [os.path.join(p, "steamapps") for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
        except OSError:
            pass
    for lib in dict.fromkeys(libs):
        try:
            with open(os.path.join(lib, f"appmanifest_{app_id}.acf"), encoding="utf-8", errors="replace") as f:
                m = re.search(r'"name"\s+"([^"]+)"', f.read())
                if m:
                    return m.group(1)
        except OSError:
            continue
    return None


load_user_aliases()


def canonical(key):
    return ALIASES.get(key.lower(), key)


def is_builtin_excluded(app_id):
    low = app_id.lower()
    return any(s in low for s in SHELL) or any(s in low for s in TRACKER_SELF)


def resolve(resource_class, desktop_file):
    """Identity for a window, or None when there is nothing to identify."""
    key = (desktop_file or resource_class or "").removesuffix(".desktop").strip()
    if not key:
        return None
    app_id = canonical(key)
    found = lookup_desktop(app_id) or lookup_desktop(key)
    name, icon = found if found else (None, "")
    if not name:
        m = re.fullmatch(r"steam_app_(\d+)", app_id)
        name = (steam_game_name(m.group(1)) if m else None) or app_id
        icon = "steam" if m else app_id.lower()
    return Identity(app_id, name, app_id, icon or app_id.lower())
