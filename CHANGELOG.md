# Changelog

Every release and what it brings. Format: [Keep a Changelog](https://keepachangelog.com/); versions follow [Semantic Versioning](https://semver.org/). New changes are added under **Unreleased** and move to a numbered version when released.

## [Unreleased]

### Fixed
- The window and tray now always show the application icon (taskbar entry was blank).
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
