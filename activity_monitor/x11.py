"""X11 focus and idle sensors using libX11 / libXss through ctypes (no extra Python packages).
Only identity and idle time are read; window titles and contents are never touched."""
import ctypes as C
import ctypes.util

NORMAL_TYPES = {"_NET_WM_WINDOW_TYPE_NORMAL", "_NET_WM_WINDOW_TYPE_DIALOG"}


class _SSInfo(C.Structure):
    _fields_ = [("window", C.c_ulong), ("state", C.c_int), ("kind", C.c_int), ("til_or_since", C.c_ulong),
                ("idle", C.c_ulong), ("event_mask", C.c_ulong)]


_ERR = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)
_noop = _ERR(lambda d, e: 0)          # a window can vanish between two calls: ignore X errors instead of exiting


def parse_wm_class(raw):
    """WM_CLASS is 'instance\\0class\\0' -> class (falls back to instance)."""
    parts = [p for p in raw.decode("utf-8", "replace").split("\0") if p]
    return parts[1] if len(parts) > 1 else (parts[0] if parts else "")


class X11:
    def __init__(self):
        name = C.util.find_library("X11")
        if not name:
            raise OSError("libX11 not found")
        self.x = C.CDLL(name)
        x = self.x
        x.XOpenDisplay.restype, x.XOpenDisplay.argtypes = C.c_void_p, [C.c_char_p]
        x.XDefaultRootWindow.restype, x.XDefaultRootWindow.argtypes = C.c_ulong, [C.c_void_p]
        x.XInternAtom.restype, x.XInternAtom.argtypes = C.c_ulong, [C.c_void_p, C.c_char_p, C.c_int]
        x.XGetAtomName.restype, x.XGetAtomName.argtypes = C.c_void_p, [C.c_void_p, C.c_ulong]
        x.XFree.argtypes = [C.c_void_p]
        x.XSetErrorHandler.argtypes = [_ERR]
        x.XGetWindowProperty.argtypes = [C.c_void_p, C.c_ulong, C.c_ulong, C.c_long, C.c_long, C.c_int, C.c_ulong,
                                         C.POINTER(C.c_ulong), C.POINTER(C.c_int), C.POINTER(C.c_ulong),
                                         C.POINTER(C.c_ulong), C.POINTER(C.POINTER(C.c_ubyte))]
        x.XSetErrorHandler(_noop)
        self.dpy = x.XOpenDisplay(None)
        if not self.dpy:
            raise OSError("cannot open the X display")
        self.root = x.XDefaultRootWindow(self.dpy)
        self._atoms = {}
        self._ss = None

    def atom(self, name):
        if name not in self._atoms:
            self._atoms[name] = self.x.XInternAtom(self.dpy, name.encode(), 0)
        return self._atoms[name]

    def _prop(self, win, name, long_length=1024):
        """-> (format, nitems, bytes) or None."""
        t, fmt, n, after = C.c_ulong(), C.c_int(), C.c_ulong(), C.c_ulong()
        data = C.POINTER(C.c_ubyte)()
        rc = self.x.XGetWindowProperty(self.dpy, win, self.atom(name), 0, long_length, 0, 0,
                                       C.byref(t), C.byref(fmt), C.byref(n), C.byref(after), C.byref(data))
        if rc != 0 or not data or fmt.value == 0 or n.value == 0:
            if data:
                self.x.XFree(data)
            return None
        size = n.value * (8 if fmt.value == 32 else fmt.value // 8)      # format-32 items are C longs
        raw = bytes(C.cast(data, C.POINTER(C.c_ubyte * size)).contents)
        self.x.XFree(data)
        return fmt.value, n.value, raw

    def _atom_name(self, a):
        p = self.x.XGetAtomName(self.dpy, a)
        if not p:
            return ""
        s = C.cast(p, C.c_char_p).value.decode()
        self.x.XFree(p)
        return s

    def focus(self):
        """-> (resource_class, desktop_file, normal) of the active window; ('', '', False) when none; None on failure."""
        r = self._prop(self.root, "_NET_ACTIVE_WINDOW")
        if r is None:
            return None
        win = C.c_ulong.from_buffer_copy(r[2][:8]).value
        if not win:
            return "", "", False
        cls = self._prop(win, "WM_CLASS")
        gtk = self._prop(win, "_GTK_APPLICATION_ID")
        typ = self._prop(win, "_NET_WM_WINDOW_TYPE")
        normal = True
        if typ:
            atoms = [C.c_ulong.from_buffer_copy(typ[2][i * 8:(i + 1) * 8]).value for i in range(typ[1])]
            normal = any(self._atom_name(a) in NORMAL_TYPES for a in atoms)
        return (parse_wm_class(cls[2]) if cls else "", gtk[2].decode("utf-8", "replace") if gtk else "", normal)

    def idle_ms(self):
        """Milliseconds since the last input via the XScreenSaver extension; None if unavailable."""
        if self._ss is None:
            name = C.util.find_library("Xss")
            if not name:
                self._ss = False
            else:
                lib = C.CDLL(name)
                lib.XScreenSaverAllocInfo.restype = C.POINTER(_SSInfo)
                lib.XScreenSaverQueryInfo.argtypes = [C.c_void_p, C.c_ulong, C.POINTER(_SSInfo)]
                self._ss = (lib, lib.XScreenSaverAllocInfo())
        if not self._ss:
            return None
        lib, info = self._ss
        return int(info.contents.idle) if lib.XScreenSaverQueryInfo(self.dpy, self.root, info) else None
