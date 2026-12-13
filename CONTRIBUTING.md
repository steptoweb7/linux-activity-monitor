# Contributing

Thanks for helping. Bug reports with your desktop, session type (Wayland/X11) and distribution are the most valuable contribution right now, especially from GNOME and X11 users.

## Keep the docs current

Every user-visible change (feature, option, fix) goes into [CHANGELOG.md](CHANGELOG.md) under `Unreleased`, with what it brings for the user.

## Setup and tests

```bash
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests
```

Requires Python 3 and PySide6 (`sudo dnf install python3-pyside6` on Fedora). Please add or update tests with your change; the pure-Python parts (engine, sensors, power model) are unit-tested without a desktop.

## Rules of the project

- Local only: no telemetry, network calls, accounts or cloud features.
- Never invent data. A sensor that is unavailable shows **N/A**.
- English UI, keep the existing visual design (see `activity_monitor/theme.py`).
- Do not claim support for an environment you have not tested.
- No personal data, private configs or real databases in commits.

## Adding a distribution

1. Create `packaging/distros/<id>.sh` (`<id>` is the `ID` or one of the `ID_LIKE` values in `/etc/os-release`) defining `DISTRO_NAME` and `distro_install_deps()`.
2. Test a clean install and the uninstall, then list the environment in the README table as tested.

## Adding a sensor backend

Backends are chosen in `activity_monitor/sensors.py` (`choose()`); the collector starts them in `activity_monitor/collector.py`. A focus backend must call `engine.focus_changed(...)`; an idle backend `engine.idle_changed(...)`. Add unit tests for the selection logic.

## Pull requests

Keep them focused, describe what you tested (desktop and session type), and update `CHANGELOG.md`.
