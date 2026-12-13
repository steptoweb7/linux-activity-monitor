"""Desktop-environment detection and sensor-backend selection (pure Python, unit-tested).

Focus (which app has the keyboard focus) and idle (is the user away) are provided by one backend each:

  focus:  "kwin"            KWin script (KDE Plasma, Wayland and X11)
          "gnome-extension" GNOME Shell extension that reports focus over D-Bus (GNOME on Wayland)
          "x11"             _NET_ACTIVE_WINDOW polling (any X11 session)
          None              no supported backend: shown as N/A, nothing is guessed
  idle:   "mutter"          org.gnome.Mutter.IdleMonitor (GNOME, Wayland and X11)
          "wayland"         ext-idle-notify (KDE and other compositors that implement it)
          "x11"             XScreenSaver extension (X11 sessions)
          None              unavailable: shown as N/A
"""
import os
from collections import namedtuple

Environment = namedtuple("Environment", "desktop session")
Backends = namedtuple("Backends", "focus idle")


def detect(environ=None):
    env = os.environ if environ is None else environ
    names = [n.lower() for n in (env.get("XDG_CURRENT_DESKTOP", "") or env.get("DESKTOP_SESSION", "")).replace(";", ":").split(":")]
    if any(n in ("kde", "plasma") for n in names):
        desktop = "kde"
    elif any("gnome" in n for n in names):
        desktop = "gnome"
    else:
        desktop = "other"
    session = (env.get("XDG_SESSION_TYPE", "") or "").lower()
    if session not in ("wayland", "x11"):
        session = "wayland" if env.get("WAYLAND_DISPLAY") else "x11" if env.get("DISPLAY") else "unknown"
    return Environment(desktop, session)


def choose(env):
    """Pick the backends for an environment. No fallbacks that would silently produce wrong data."""
    if env.desktop == "kde":
        focus = "kwin"
    elif env.desktop == "gnome" and env.session == "wayland":
        focus = "gnome-extension"
    elif env.session == "x11":
        focus = "x11"
    else:
        focus = None
    if env.desktop == "gnome":
        idle = "mutter"
    elif env.session == "wayland":
        idle = "wayland"
    elif env.session == "x11":
        idle = "x11"
    else:
        idle = None
    return Backends(focus, idle)


LABELS = {"kwin": "KWin script", "gnome-extension": "GNOME Shell extension", "x11": "X11", "mutter": "GNOME Mutter",
          "wayland": "Wayland idle protocol", None: "none"}


class IdlePoller:
    """Turns an 'idle milliseconds' reading into IDLE / RESUME events (used by the polling idle backends)."""

    def __init__(self, read_ms, timeout_ms, on_idle, on_resume, on_error=None):
        self.read_ms, self.timeout_ms = read_ms, timeout_ms
        self.on_idle, self.on_resume, self.on_error = on_idle, on_resume, on_error
        self.idle = False
        self.ok = None

    def poll(self):
        try:
            ms = self.read_ms()
        except Exception:
            ms = None
        if ms is None:
            if self.ok is not False:
                self.ok = False
                if self.on_error:
                    self.on_error()
            return
        self.ok = True
        if ms >= self.timeout_ms and not self.idle:
            self.idle = True
            self.on_idle()
        elif ms < self.timeout_ms and self.idle:
            self.idle = False
            self.on_resume()
