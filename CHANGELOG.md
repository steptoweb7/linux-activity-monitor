# Changelog

Every release and what it brings. Format: [Keep a Changelog](https://keepachangelog.com/); versions follow [Semantic Versioning](https://semver.org/). New changes are added under **Unreleased** and move to a numbered version when released.

## [Unreleased]

## [0.3.0] - 2026-12-21

### Fixed
- "Tracking was unavailable for ..." no longer counts the time the PC was powered off or asleep, only time it was on without the collector running.
- The window waits at most 2 s for the collector when reading status (it used to wait up to 25 s and could show "not responding"); actions such as reports and history deletion still wait longer.
- Read-only lists (Top 5 tabs, Categories): a click now always highlights the row under the mouse and the highlight stays through refreshes; the keyboard focus ring no longer appears after a mouse click, and a tooltip shows the full text of shortened names.

### Added
- Overview: the PC uptime card shows "Screen locked: X" (time the PC was on with the screen locked, already included in the uptime).
- Freeze diagnostics: if the window's event loop is blocked for 8 s, the Python stacks are written to `freeze.log` in the local data folder.
- **Top 5 tabs** in a browser's detail view (KDE Plasma). New Settings option **Browser tabs** (off by default) stores the active tab's title next to the browser's time; tab switches split the time per tab. Each row shows the site and a shortened title (e.g. `emag.ro · Carcase PC Corenia`); the site is looked up read-only in the browser's own history on this computer and is never stored. Only browser windows are read, never URLs or page contents. See SECURITY.md.

### Changed
- Durations everywhere (pages, charts, tooltips, reports) now always show hours and minutes with padded minutes: `10h 20m`, `6h 05m`, `2h 00m`, `0h 45m`.
- Daily Uptime keeps counting in real time (Current Uptime still shows hours, minutes and seconds).

## [0.2.0] - 2026-12-13

### Added
- Overview: **PC uptime** card with *Current Uptime* (awake time since the last start, ticking every second, resets on shutdown/restart) and *Daily Uptime* (awake time of the selected day summed over every start and stop; Weekly/Monthly with a daily average and per-day chart). Idle and locked time count; power-off, sleep and hibernate do not. Built from the persisted power history, so it survives restarts and keeps daily, weekly and monthly history.

## [0.1.2] - 2026-12-13

### Added
- Power chart: a value scale (kWh or your currency) next to the bars. Energy and Cost have the same shape when the tariff is constant, so the toggle looked like it did nothing.
- Optional `aliases.json` in the config directory (`{"other.id": "canonical.id"}`) to merge an app that appears under two ids, so its time and energy are counted once.

### Fixed
- Power: an integrated AMD GPU's socket power (`power1_input`) is no longer attributed to apps as separate "GPU power"; it is already part of the CPU package energy read from RAPL, so it was counted twice. The diagnostics explain this.
- Power: the live card separates what is measured (DC watts at the PSU output) from what is estimated (AC watts from the efficiency curve, not verified with a wall meter).
- The window and tray now always show the application icon (the taskbar entry was blank).
- The application-menu icon did not show on KDE: the installer no longer writes a GTK icon cache and refreshes the desktop cache instead.

### Changed
- New application icon (PNG set 16-512 px) in the menu, taskbar and tray.

## [0.1.1] - 2026-12-13

### Added
- **Power usage per app**: opening an app from Overview now shows a "Power usage" card under its screen-time charts, for the selected Day / Week / Month: estimated energy (with CPU / GPU split), electricity cost in your currency, share of the PC's total energy and live power. Shows N/A when no power data exists for the app, never zero.

### Changed
- Removed unused imports in the dashboard and models (no behaviour change).

## [0.1.0] - 2026-12-13

First public pre-release.

### Added
- **Screen time**: active time per app, website, category and hour; Day / Week / Month views, timeline, detail view per app, CSV export. Brings: see exactly where your time goes.
- **Accurate counting**: idle, lock screen, suspend, display-off and paused time are never counted; crashes lose at most 10 s; unknown periods show as unknown, not zero.
- **Power usage and cost**: live and historical energy from the power supply sensor, tariff history, any currency, weekly report, Top 5 energy consumers (estimated), CSV export. Brings: know what your PC costs to run.
- **Productivity insights**: productive / neutral / distracting categories, 0-100 score, comparisons, best hours, daily goals, weekly report.
- **PC activity timeline**: boots, shutdowns, restarts, sleep, wake, lock and idle, imported from the systemd journal, with uptime statistics.
- **Sensors for several desktops**: KDE (KWin script), X11, GNOME (Mutter idle and a GNOME Shell extension), auto-detected; unavailable sensors show N/A.
- **Settings**: theme, pause, idle threshold, exclusions, retention, export, delete history, productivity classes and goals, power source/interval/calibration/currency/tariffs.
- **Interface**: Apple-inspired design, Light and Dark, tray icon with pause/resume, single-instance dashboard.
- **Install**: one-command installer (dependencies, app-menu entry, optional autostart, update without data loss, uninstall with or without data removal), RPM for Fedora, GitHub Actions for tests, RPM build and releases.

### Known limitations
- Only Fedora KDE Plasma (Wayland) has been tested on a real session. GNOME and X11 backends are experimental.
- Power: AC value is an estimate from the PSU's DC reading; only hwmon `corsair-psu` PSUs are supported, other machines show N/A.
- The currency defaults to USD; existing tariff values are not converted.
