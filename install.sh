#!/bin/bash
# Activity Monitor installer. Installs for the current user; sudo is only used to install dependencies.
#   ./install.sh [--autostart|--no-autostart] [--no-deps] [--prefix DIR]
#   ./install.sh --uninstall [--purge]
# Run from a checkout, or via:  curl -fsSL https://raw.githubusercontent.com/steptoweb7/linux-activity-monitor/main/install.sh | bash
set -euo pipefail

REPO="steptoweb7/linux-activity-monitor"
PREFIX="${PREFIX:-$HOME/.local}"
AUTOSTART=ask; DEPS=1; UNINSTALL=0; PURGE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --autostart) AUTOSTART=yes ;;
        --no-autostart) AUTOSTART=no ;;
        --no-deps) DEPS=0 ;;
        --prefix) PREFIX="$2"; shift ;;
        --uninstall) UNINSTALL=1 ;;
        --purge) PURGE=1 ;;
        -h|--help) sed -n '2,5p' "$0" 2>/dev/null; exit 0 ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done

UNITDIR="$PREFIX/share/systemd/user"
UUID="activity-monitor@steptoweb7.github.io"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/activity-monitor"
say() { printf '%s\n' "$*"; }

if [ "$UNINSTALL" = 1 ]; then
    systemctl --user disable --now activity-monitor.service activity-monitor-collector.service 2>/dev/null || true
    rm -f "$UNITDIR"/activity-monitor.service "$UNITDIR"/activity-monitor-collector.service
    rm -rf "$PREFIX/share/activity-monitor" "$PREFIX/share/gnome-shell/extensions/$UUID"
    rm -f "$PREFIX/bin/activity-monitor" "$PREFIX/share/applications/activity-monitor.desktop" \
          "$PREFIX/share/icons/hicolor/scalable/apps/activity-monitor.svg" "$PREFIX"/share/icons/hicolor/*/apps/activity-monitor.png
    systemctl --user daemon-reload 2>/dev/null || true
    if [ "$PURGE" = 1 ]; then
        rm -rf "$DATA" "${XDG_CONFIG_HOME:-$HOME/.config}/activity-monitor"
        say "Activity Monitor removed, including your data."
    else
        say "Activity Monitor removed. Your data is kept in $DATA (re-run with --purge to delete it)."
    fi
    exit 0
fi

# --- locate the sources (checkout, or download the latest release) ---
SRC=""
[ -f "${BASH_SOURCE[0]:-}" ] && SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"   # empty when piped from curl
TMP=""
if [ ! -d "$SRC/activity_monitor" ]; then
    command -v curl >/dev/null || { say "curl is required." >&2; exit 1; }
    TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
    say "Downloading the latest release..."
    curl -fsSL "https://github.com/$REPO/releases/latest/download/activity-monitor.tar.gz" | tar -xz -C "$TMP" --strip-components=1
    SRC="$TMP"
fi

# --- dependencies (the only step that may need root) ---
if [ "$DEPS" = 1 ]; then
    . /etc/os-release 2>/dev/null || true
    MODULE=generic
    for id in ${ID:-} ${ID_LIKE:-}; do [ -f "$SRC/packaging/distros/$id.sh" ] && { MODULE=$id; break; }; done
    . "$SRC/packaging/distros/$MODULE.sh"
    say "Installing dependencies for $DISTRO_NAME (sudo may ask for your password)..."
    distro_install_deps
fi
python3 -c "import PySide6.QtDBus" 2>/dev/null || { say "PySide6 (Qt for Python) is missing: install it and re-run." >&2; exit 1; }

# --- install (user level) ---
"$SRC/packaging/stage.sh" "$SRC" "" "$PREFIX" "$UNITDIR"
command -v update-desktop-database >/dev/null && update-desktop-database "$PREFIX/share/applications" 2>/dev/null || true
# KDE and GNOME pick up user icons by directory timestamp; a GTK cache without index.theme would hide them
touch "$PREFIX/share/icons/hicolor" "$PREFIX"/share/icons/hicolor/*/apps 2>/dev/null || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
systemctl --user daemon-reload 2>/dev/null || true

if [ "$AUTOSTART" = ask ]; then
    AUTOSTART=no
    if ( exec < /dev/tty ) 2>/dev/null; then      # only ask when a terminal is really available
        printf 'Start Activity Monitor automatically at login? [Y/n] '
        if read -r ans < /dev/tty; then
            case "$ans" in n|N|no|NO) AUTOSTART=no ;; *) AUTOSTART=yes ;; esac
        fi
    fi
fi
if [ "$AUTOSTART" = yes ]; then
    systemctl --user enable --now activity-monitor-collector.service activity-monitor.service || say "Could not enable autostart here (no systemd user session). Run: activity-monitor enable-autostart"
    say "Autostart enabled."
fi
case ":${XDG_CURRENT_DESKTOP:-}:" in *GNOME*)
    say "GNOME detected: enable the window sensor with  gnome-extensions enable $UUID  (log out and in once if it is not listed). Experimental: not yet tested on GNOME." ;;
esac
case ":$PATH:" in *":$PREFIX/bin:"*) ;; *) say "Note: add $PREFIX/bin to your PATH to run 'activity-monitor' from a terminal." ;; esac
say "Done. Open \"Activity Monitor\" from your application menu."
