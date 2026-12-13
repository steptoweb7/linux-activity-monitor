# Security Policy

## Privacy model

Activity Monitor stores everything locally in `~/.local/share/activity-monitor/` (SQLite, file mode 0600). It has no telemetry, no accounts and makes no network connections. It runs as your normal user and needs no root privileges; `sudo` is used only by the installer to install dependencies.

It records which application has focus, when you are idle, lock/sleep state and system power readings. It does **not** record keystrokes, window contents or screen contents.

Optional **Browser tabs** (Settings, off by default, KDE Plasma only): when turned on, the title of a browser's active tab (the browser window title, e.g. "Netflix") is stored next to the browser's time to show a Top 5 tabs list. Only browser windows are read, never URLs or page contents, and nothing leaves your computer. Titles can contain personal information, so keep this off if that matters to you; turning it off stops recording titles (already stored ones stay until you delete history).

## Supported versions

Security fixes go to the latest release.

## Reporting a vulnerability

Please report privately through GitHub: **Security tab > Report a vulnerability** on this repository. Do not open a public issue for security problems. Expect an initial reply within about a week; this is a volunteer project.
