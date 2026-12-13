# Roadmap

What is planned, and what each step brings. This is a direction, not a promise: there are no fixed dates, and priorities follow bug reports and contributions. Released changes are in [CHANGELOG.md](CHANGELOG.md).

Status words: **Released**, **Next** (being worked on or first in line), **Planned**, **Idea** (not decided).

## 0.1.x: stabilise (Next)

| Item | What it brings |
|---|---|
| Real-session testing on GNOME (Wayland and X11) and KDE X11 | Moves those environments from "implemented, untested" to "tested" in the README table, with fixes found along the way |
| Bug fixes from first user reports | A solid first release on more machines and hardware |
| Settings toggle "Start at login" | Switch autostart on or off from the app instead of the terminal |

## 0.2: wider hardware and distributions (Planned)

| Item | What it brings |
|---|---|
| Installer modules for Ubuntu/Debian and Arch (`packaging/distros/`) | One-command install beyond Fedora, listed as supported only after a clean-install test |
| More power sources: other PSUs through hwmon, laptop battery discharge, smart plugs | Real power and cost numbers on more machines instead of N/A |
| Per-app attribution without root-only counters | CPU energy estimates on systems where RAPL is restricted |
| Notifications and reports polish | Clearer weekly reports, notification actions |

## 0.3: more insight (Planned)

| Item | What it brings |
|---|---|
| App limits and focus goals per app or category | Gentle reminders when a limit is reached |
| Custom categories and per-app category editing in the UI | Classify apps without editing a file |
| Data export/import (CSV, JSON) and database backup | Move history between machines, keep backups |
| Localisation framework | Translations of the interface (English stays the default) |

## Later (Idea)

- Flatpak packaging.
- Multi-monitor and per-window detail where the desktop allows it.
- Optional local-only API for other tools.

## Principles that will not change

All data stays local; no telemetry, accounts or cloud; unavailable sensors show N/A instead of invented data; no compatibility is claimed for environments that were not tested.
