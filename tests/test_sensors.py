import unittest

from activity_monitor import sensors as S, x11


class DetectTests(unittest.TestCase):
    def pick(self, desktop, session):
        return S.choose(S.detect({"XDG_CURRENT_DESKTOP": desktop, "XDG_SESSION_TYPE": session}))

    def test_kde_wayland(self):
        self.assertEqual(self.pick("KDE", "wayland"), S.Backends("kwin", "wayland"))

    def test_kde_x11(self):
        self.assertEqual(self.pick("KDE", "x11"), S.Backends("kwin", "x11"))

    def test_gnome_wayland_uses_extension_and_mutter(self):
        self.assertEqual(self.pick("GNOME", "wayland"), S.Backends("gnome-extension", "mutter"))

    def test_gnome_x11_and_ubuntu_style_names(self):
        self.assertEqual(self.pick("ubuntu:GNOME", "x11"), S.Backends("x11", "mutter"))

    def test_unknown_wayland_desktop_has_no_focus_sensor(self):
        self.assertEqual(self.pick("sway", "wayland"), S.Backends(None, "wayland"))

    def test_nothing_known(self):
        self.assertEqual(S.choose(S.detect({})), S.Backends(None, None))

    def test_session_type_falls_back_to_display_variables(self):
        self.assertEqual(S.detect({"WAYLAND_DISPLAY": "wayland-0"}).session, "wayland")
        self.assertEqual(S.detect({"DISPLAY": ":0"}).session, "x11")


class IdlePollerTests(unittest.TestCase):
    def make(self, readings):
        ev, it = [], iter(readings)
        p = S.IdlePoller(lambda: next(it), 1000, lambda: ev.append("idle"), lambda: ev.append("resume"),
                         lambda: ev.append("error"))
        return p, ev

    def test_idle_then_resume_fire_once(self):
        p, ev = self.make([0, 1500, 2500, 10])
        for _ in range(4):
            p.poll()
        self.assertEqual(ev, ["idle", "resume"])

    def test_unavailable_sensor_reports_error_once(self):
        p, ev = self.make([None, None, None])
        for _ in range(3):
            p.poll()
        self.assertEqual(ev, ["error"])

    def test_exception_counts_as_unavailable(self):
        def boom():
            raise OSError
        ev = []
        S.IdlePoller(boom, 1, lambda: None, lambda: None, lambda: ev.append("error")).poll()
        self.assertEqual(ev, ["error"])


class X11Tests(unittest.TestCase):
    def test_wm_class_parsing(self):
        self.assertEqual(x11.parse_wm_class(b"navigator\0Firefox\0"), "Firefox")
        self.assertEqual(x11.parse_wm_class(b"solo\0"), "solo")
        self.assertEqual(x11.parse_wm_class(b""), "")


if __name__ == "__main__":
    unittest.main()
