# Security Policy

## Privacy model

Activity Monitor stores everything locally in `~/.local/share/activity-monitor/` (SQLite, file mode 0600). It has no telemetry, no accounts and makes no network connections. It runs as your normal user and needs no root privileges; `sudo` is used only by the installer to install dependencies.

It records which application has focus, when you are idle, lock/sleep state and system power readings. It does **not** record keystrokes, window contents or screen contents.

## Supported versions

Security fixes go to the latest release.

## Reporting a vulnerability

Please report privately through GitHub: **Security tab > Report a vulnerability** on this repository. Do not open a public issue for security problems. Expect an initial reply within about a week; this is a volunteer project.
