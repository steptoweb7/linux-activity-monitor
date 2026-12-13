# Changelog

All notable changes are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/) and the project uses [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-13

First public pre-release.

### Added
- Screen time tracking by app, website, category and hour with Day / Week / Month views and CSV export.
- Power usage and electricity cost (hwmon PSU sensor), tariff history, configurable currency, weekly report, Top 5 energy consumers (estimated).
- Productivity insights page with score, goals and weekly report.
- PC activity timeline (boots, shutdowns, sleep, wake, lock, idle) from the systemd journal.
- Sensor backends: KDE (KWin script), X11, GNOME (Mutter idle monitor and a GNOME Shell extension). Unavailable sensors show N/A.
- Light and Dark appearance, tray icon with pause/resume.
- Installer (`install.sh`) with dependency installation, application-menu entry, optional autostart, update and uninstall with or without data removal.
- RPM package for Fedora and GitHub Actions for tests, RPM build and releases.

### Notes
- The currency defaults to USD; set yours in Settings > Power. Existing tariff values are not converted.

### Known limitations
- Only Fedora KDE Plasma (Wayland) has been tested on a real session. GNOME and X11 backends are experimental.
