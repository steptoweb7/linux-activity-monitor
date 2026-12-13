# Activity Monitor

An open-source activity monitor for Linux. Track screen time, app usage, energy consumption, electricity costs, productivity and system activity in a clean, Apple-inspired interface.

Everything stays on your computer: no telemetry, no accounts, no cloud, no network access.

| Light | Dark |
|---|---|
| ![Screen time, light](docs/screenshots/light-overview.png) | ![Screen time, dark](docs/screenshots/dark-overview.png) |
| ![Power usage, light](docs/screenshots/light-power.png) | ![Power usage, dark](docs/screenshots/dark-power.png) |
| ![Productivity, light](docs/screenshots/light-productivity.png) | ![Productivity, dark](docs/screenshots/dark-productivity.png) |
| ![PC timeline, light](docs/screenshots/light-pc.png) | ![PC timeline, dark](docs/screenshots/dark-pc.png) |

> The screenshots are rendered by the real interface from **synthetic demo data** (`tools/screenshots.py`), not from a real person's activity.

## Features

- **Screen time**: active time per app, website (browser domain), category and hour; Day / Week / Month views; timeline; CSV export.
- **Accurate by design**: only the focused app counts while you are active; idle, lock screen, suspend, display-off and paused time are never counted; gaps are shown as unknown, not zero.
- **Power usage & cost**: live and historical energy (Wh/kWh) from the power supply's own sensor when available; electricity cost from your own tariff, with tariff history and any currency; weekly report. Top 5 energy consumers (CPU/GPU attribution, clearly labelled *Estimated*).
- **Productivity insights**: configurable productive / neutral / distracting categories, a 0-100 score, comparisons, most productive hours, daily goals, weekly report.
- **PC activity timeline**: boots, shutdowns, restarts, sleep, wake, lock and idle, imported from the systemd journal, with uptime and active-vs-inactive statistics.
- **Background-friendly**: a small headless collector and a separate dashboard; the tray icon lets you pause tracking. Light and Dark follow your desktop.
- **Hardware independent**: sensors are auto-detected. Anything your machine does not provide shows **N/A**; nothing is invented.

## Tested environments

Be aware of what has and has not been verified. Compatibility is **not** claimed for anything not listed as tested.

| Environment | Status |
|---|---|
| Fedora KDE Plasma 6, Wayland | **Tested** (developed and used daily on it) |
| Fedora KDE Plasma, X11 | Implemented, not tested on a real session (X11 sensor smoke-tested under XWayland only) |
| Fedora Workstation (GNOME), Wayland | Implemented (idle via Mutter, focus via the bundled GNOME Shell extension), **not tested** |
| Fedora Workstation (GNOME), X11 | Implemented, **not tested** |
| Other distributions | Not supported yet; the installer is modular (see [CONTRIBUTING.md](CONTRIBUTING.md)) |

Install tests on a clean Fedora container (dependencies, unit tests, RPM install) are part of the CI workflow. They cannot replace tests on real GNOME and KDE sessions; reports are welcome.

## Install

### Fedora, one command (user-level, installs dependencies with `sudo dnf`)

```bash
curl -fsSL https://raw.githubusercontent.com/steptoweb7/linux-activity-monitor/main/install.sh | bash
```

It installs for your user only (`~/.local`), adds an *Activity Monitor* entry to the application menu and asks whether to start it automatically at login. Options: `--autostart`, `--no-autostart`, `--no-deps`.

### Fedora, RPM

```bash
sudo dnf install https://github.com/steptoweb7/linux-activity-monitor/releases/latest/download/activity-monitor.noarch.rpm
activity-monitor enable-autostart     # optional: start at login
```

### From a checkout

```bash
git clone https://github.com/steptoweb7/linux-activity-monitor.git
cd linux-activity-monitor && ./install.sh
```

**GNOME on Wayland:** also enable the focus extension once: `gnome-extensions enable activity-monitor@steptoweb7.github.io` (log out and in if it is not listed yet). Experimental.

## Update

Run the install command again. Your data lives in `~/.local/share/activity-monitor/` and is never touched by an update. For the RPM: `sudo dnf upgrade https://.../activity-monitor.noarch.rpm`.

## Uninstall

```bash
curl -fsSL https://raw.githubusercontent.com/steptoweb7/linux-activity-monitor/main/install.sh | bash -s -- --uninstall           # keeps your data
curl -fsSL https://raw.githubusercontent.com/steptoweb7/linux-activity-monitor/main/install.sh | bash -s -- --uninstall --purge   # also deletes your data
```

RPM: `sudo dnf remove activity-monitor` (your data stays; delete `~/.local/share/activity-monitor` to remove it). Disable autostart with `activity-monitor disable-autostart`.

## How it works

```
collector (systemd user service)   ->   SQLite (WAL, 0600)   <-   dashboard + tray (read-only)
  focus   KWin script | GNOME extension | X11
  idle    Wayland idle protocol | Mutter | XScreenSaver
  lock / sleep   logind, ScreenSaver D-Bus
  power   PSU hwmon (+ RAPL / GPU / fdinfo for per-app attribution)
```

Sensor backends live in `activity_monitor/sensors.py` and are picked from `XDG_CURRENT_DESKTOP` and `XDG_SESSION_TYPE`. No root is needed at runtime.

### Known limitations

- Power: AC consumption is an **estimate** derived from the power supply's DC reading using a generic efficiency curve; it is not a wall-meter measurement. Only PSUs exposing power through hwmon (currently the Corsair `corsair-psu` driver) are implemented; otherwise power shows N/A. Per-app attribution is an estimate; CPU attribution needs readable RAPL counters and may be N/A when the kernel restricts them.
- Processes shorter than the 5-second sampling interval are not attributed.
- History for lock, idle and active states exists only from the moment the collector started; boots, shutdowns and sleeps are read back from the journal.

## Development

```bash
python3 -m venv --system-site-packages .venv && . .venv/bin/activate   # or use system PySide6
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests
python3 tools/screenshots.py docs/screenshots-out   # demo-data screenshots
packaging/build-release.sh                          # tarball + RPM into dist/
```

## Roadmap

Planned work and what each step brings: [ROADMAP.md](ROADMAP.md). Released changes: [CHANGELOG.md](CHANGELOG.md).

## License

MIT, see [LICENSE](LICENSE). Third-party components and their licenses: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
