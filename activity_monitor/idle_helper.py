"""Idle sensor: ext-idle-notify-v1/v2 over libwayland-client (ctypes, no headers or keylogging needed).

Usage: python -m activity_monitor.idle_helper <timeout_ms>
Prints one line per event on stdout: "READY <version>", "IDLE", "RESUME", or "ERROR <why>".
Uses get_input_idle_notification (v2) when the compositor has it, so idle inhibitors (video, games)
do not mask real user inactivity; falls back to v1.
"""
import ctypes as C
import sys


class WlInterface(C.Structure):
    pass


class WlMessage(C.Structure):
    _fields_ = [("name", C.c_char_p), ("signature", C.c_char_p), ("types", C.POINTER(C.POINTER(WlInterface)))]


WlInterface._fields_ = [("name", C.c_char_p), ("version", C.c_int), ("method_count", C.c_int),
                        ("methods", C.POINTER(WlMessage)), ("event_count", C.c_int),
                        ("events", C.POINTER(WlMessage))]
PIface = C.POINTER(WlInterface)


def say(*a):
    print(*a, flush=True)


def main(timeout_ms):
    try:
        lib = C.CDLL("libwayland-client.so.0")
    except OSError as e:
        say("ERROR", f"libwayland-client: {e}")
        return 2
    lib.wl_display_connect.restype = C.c_void_p
    lib.wl_display_connect.argtypes = [C.c_char_p]
    lib.wl_display_get_registry = None  # not exported as a symbol (inline); marshal manually below
    for fn in ("wl_proxy_marshal_flags",):
        getattr(lib, fn).restype = C.c_void_p
    lib.wl_proxy_add_listener.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p]
    lib.wl_display_roundtrip.argtypes = [C.c_void_p]
    lib.wl_display_dispatch.argtypes = [C.c_void_p]

    display = lib.wl_display_connect(None)
    if not display:
        say("ERROR", "no wayland display")
        return 2

    registry_iface = WlInterface.in_dll(lib, "wl_registry_interface")
    seat_iface = WlInterface.in_dll(lib, "wl_seat_interface")

    # --- interfaces we describe by hand ---
    notif_events = (WlMessage * 2)(WlMessage(b"idled", b"", None), WlMessage(b"resumed", b"", None))
    notif_methods = (WlMessage * 1)(WlMessage(b"destroy", b"", None))
    notif = WlInterface(b"ext_idle_notification_v1", 1, 1, notif_methods, 2, notif_events)
    n_types = (PIface * 3)(C.pointer(notif), None, C.pointer(seat_iface))
    n_types2 = (PIface * 3)(C.pointer(notif), None, C.pointer(seat_iface))
    notifier_methods = (WlMessage * 3)(
        WlMessage(b"destroy", b"", None),
        WlMessage(b"get_idle_notification", b"nuo", n_types),
        WlMessage(b"get_input_idle_notification", b"2nuo", n_types2))
    notifier = WlInterface(b"ext_idle_notifier_v1", 2, 3, notifier_methods, 0, None)

    # wl_display.get_registry is opcode 1 on the display proxy
    marshal = lib.wl_proxy_marshal_flags
    marshal.restype = C.c_void_p
    registry = marshal(C.c_void_p(display), 1, C.byref(registry_iface), 1, 0, None)

    found = {}
    GLOBAL = C.CFUNCTYPE(None, C.c_void_p, C.c_void_p, C.c_uint32, C.c_char_p, C.c_uint32)
    REMOVE = C.CFUNCTYPE(None, C.c_void_p, C.c_void_p, C.c_uint32)

    def on_global(_d, _r, name, iface, version):
        found.setdefault(iface.decode(), (name, version))

    reg_listener = (C.c_void_p * 2)(
        C.cast(GLOBAL(on_global), C.c_void_p).value, C.cast(REMOVE(lambda *a: None), C.c_void_p).value)
    keep = [GLOBAL(on_global)]
    cb_global = GLOBAL(on_global)
    cb_remove = REMOVE(lambda *a: None)
    reg_listener = (C.c_void_p * 2)(C.cast(cb_global, C.c_void_p).value, C.cast(cb_remove, C.c_void_p).value)
    lib.wl_proxy_add_listener(registry, reg_listener, None)
    lib.wl_display_roundtrip(display)

    if "ext_idle_notifier_v1" not in found or "wl_seat" not in found:
        say("ERROR", "compositor lacks ext-idle-notify-v1")
        return 3

    def bind(iface_struct, name_version, want):
        name, version = name_version
        ver = min(version, want)
        marshal.argtypes = None
        return marshal(C.c_void_p(registry), 0, C.byref(iface_struct), ver, 0,
                       C.c_uint32(name), iface_struct.name, C.c_uint32(ver), None), ver

    seat, _ = bind(seat_iface, found["wl_seat"], 1)
    manager, ver = bind(notifier, found["ext_idle_notifier_v1"], 2)
    opcode = 2 if ver >= 2 else 1
    note = marshal(C.c_void_p(manager), opcode, C.byref(notif), ver, 0, None,
                   C.c_uint32(int(timeout_ms)), C.c_void_p(seat))

    EVENT = C.CFUNCTYPE(None, C.c_void_p, C.c_void_p)
    cb_idle = EVENT(lambda *a: say("IDLE"))
    cb_resume = EVENT(lambda *a: say("RESUME"))
    n_listener = (C.c_void_p * 2)(C.cast(cb_idle, C.c_void_p).value, C.cast(cb_resume, C.c_void_p).value)
    lib.wl_proxy_add_listener(note, n_listener, None)
    lib.wl_display_roundtrip(display)
    say("READY", f"v{ver}")
    while lib.wl_display_dispatch(display) != -1:
        pass
    say("ERROR", "wayland connection closed")
    return 1


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 300_000))
