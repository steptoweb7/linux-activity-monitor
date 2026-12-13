"""Dashboard + tray entry point: `python -m activity_monitor [--background]`.
The collector (`-m activity_monitor.collector`) runs separately; closing the window only hides it to the tray."""
import glob
import os
import sys

from PySide6.QtCore import QObject, QTimer, Slot, ClassInfo
from PySide6.QtDBus import QDBusConnection, QDBusInterface
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import theme as T
from .dashboard import CollectorClient, MainWindow
from .store import Store, default_db_path

DASH_SERVICE, DASH_PATH, DASH_IFACE = "io.github.steptoweb7.ActivityMonitor.Dashboard", "/Dashboard", "io.github.steptoweb7.ActivityMonitor.Dashboard"


@ClassInfo({"D-Bus Interface": DASH_IFACE})
class ShowService(QObject):
    def __init__(self, show):
        super().__init__()
        self._show = show

    @Slot()
    def Show(self):
        self._show()


class DashboardWindow(MainWindow):
    def closeEvent(self, e):  # keep running in the tray
        e.ignore()
        self.hide()


def app_icon():
    """The installed theme icon, or the SVG shipped next to the package (user-level installs, checkouts)."""
    here = os.path.dirname(os.path.abspath(__file__))
    icon = QIcon()
    for pattern in ("../../icons/hicolor/*/apps/activity-monitor.png", "../packaging/icons/*/activity-monitor.png"):
        for path in sorted(glob.glob(os.path.normpath(os.path.join(here, pattern)))):
            icon.addFile(path)
        if not icon.isNull():
            return icon
    return QIcon.fromTheme("activity-monitor", QIcon.fromTheme("preferences-system-time"))


def main(argv=None):
    argv = argv if argv is not None else sys.argv
    app = QApplication(argv)
    app.setApplicationName("Activity Monitor")
    app.setDesktopFileName("activity-monitor")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())
    bus = QDBusConnection.sessionBus()
    if not bus.registerService(DASH_SERVICE):  # already running: just raise its window
        if "--background" not in argv:
            QDBusInterface(DASH_SERVICE, DASH_PATH, DASH_IFACE, bus).call("Show")
        return 0
    f = QFont(T.FONT_FAMILY)
    f.setPixelSize(T.SIZE_BODY)
    app.setFont(f)
    path = default_db_path()
    if not os.path.exists(path):
        Store(path).con.close()  # first run before the collector: create the schema once
    store = Store(path, readonly=True)
    client = CollectorClient()
    win = DashboardWindow(store, client)
    app.styleHints().colorSchemeChanged.connect(lambda *_: win.apply_theme())

    def show():
        win.show()
        win.raise_()
        win.activateWindow()

    bus.registerObject(DASH_PATH, ShowService(show), QDBusConnection.ExportAllSlots)

    icon = app_icon()
    tray = QSystemTrayIcon(icon)
    menu = QMenu()
    menu.addAction("Open Activity", show)
    pause = menu.addAction("Pause tracking")

    def toggle_pause():
        st = client.status()
        client.call("SetPaused", not (st and st["paused"]))
        QTimer.singleShot(300, update_tray)

    pause.triggered.connect(toggle_pause)
    menu.addSeparator()
    menu.addAction("Quit dashboard", app.quit)  # the collector keeps tracking
    tray.setContextMenu(menu)
    tray.activated.connect(lambda r: show() if r in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)

    def update_tray():
        st = client.status()
        if st is None:
            tray.setToolTip("Activity — collector not running")
        elif st["paused"]:
            tray.setToolTip("Activity — tracking paused")
        else:
            tray.setToolTip("Activity — tracking active")
        pause.setText("Resume tracking" if st and st["paused"] else "Pause tracking")

    update_tray()
    t = QTimer()
    t.timeout.connect(update_tray)
    t.start(10000)
    tray.show()
    if "--background" not in argv:
        show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
