#!/bin/sh
# Copies the application into a prefix. Used by install.sh (user install) and by the RPM spec.
# usage: stage.sh SRC DESTDIR PREFIX UNITDIR     (UNITDIR is relative to DESTDIR, e.g. /usr/lib/systemd/user)
set -e
SRC=$1; DESTDIR=$2; PREFIX=$3; UNITDIR=$4
APPDIR=$PREFIX/share/activity-monitor
D=$DESTDIR$PREFIX
install -d "$DESTDIR$APPDIR" "$D/bin" "$D/share/applications" "$DESTDIR$UNITDIR"
rm -rf "$DESTDIR$APPDIR/activity_monitor"
cp -r "$SRC/activity_monitor" "$DESTDIR$APPDIR/activity_monitor"
find "$DESTDIR$APPDIR" -name __pycache__ -prune -exec rm -rf {} +
sed "s|@APPDIR@|$APPDIR|" "$SRC/packaging/activity-monitor.in" > "$D/bin/activity-monitor"
chmod 755 "$D/bin/activity-monitor"
for u in activity-monitor-collector activity-monitor; do
    sed "s|@BINDIR@|$PREFIX/bin|" "$SRC/packaging/systemd/$u.service.in" > "$DESTDIR$UNITDIR/$u.service"
done
install -m 644 "$SRC/packaging/activity-monitor.desktop" "$D/share/applications/activity-monitor.desktop"
rm -f "$D/share/icons/hicolor/scalable/apps/activity-monitor.svg"      # older releases shipped an SVG
for s in 16 24 32 48 64 128 256 512; do
    install -D -m 644 "$SRC/packaging/icons/${s}x${s}/activity-monitor.png" "$D/share/icons/hicolor/${s}x${s}/apps/activity-monitor.png"
done
UUID=activity-monitor@steptoweb7.github.io
install -d "$D/share/gnome-shell/extensions/$UUID"
install -m 644 "$SRC/gnome-extension/$UUID/"* "$D/share/gnome-shell/extensions/$UUID/"
