# Third-party components

Activity Monitor's own code is MIT licensed. It is a Python application that uses the following components, installed from your distribution and **not bundled** in this repository:

| Component | Use | License |
|---|---|---|
| Python 3 | runtime | Python-2.0.1 (PSF) |
| PySide6 / Qt 6 (Qt for Python) | user interface, D-Bus | LGPL-3.0-only OR GPL-3.0-only WITH Qt-GPL-exception-1.0 |
| libX11 | X11 focus backend (loaded at runtime via ctypes) | MIT AND X11 |
| libXScreenSaver | X11 idle backend (loaded at runtime via ctypes) | MIT AND X11 |
| libwayland-client | Wayland idle backend (loaded at runtime via ctypes) | MIT |
| systemd / journalctl | service management, boot history (invoked as programs) | LGPL-2.1-or-later and others |
| Noto Sans | preferred UI font, **not bundled**; the system falls back if absent | OFL-1.1 |

The license strings above were read from the Fedora packages (`rpm -qi`). Because PySide6 is used as a dynamically linked system library and is not redistributed here, the LGPL does not extend to this project's code.
