#!/bin/sh
# Copies the application into a prefix. Used by install.sh (user install) and by the RPM spec.
# usage: stage.sh SRC DESTDIR PREFIX UNITDIR     (UNITDIR is relative to DESTDIR, e.g. /usr/lib/systemd/user)
set -e
SRC=$1; DESTDIR=$2; PREFIX=$3; UNITDIR=$4
APPDIR=$PREFIX/share/activity-monitor
D=$DESTDIR$PREFIX
install -d "$DESTDIR$APPDIR" "$D/bin" "$D/share/applications" "$D/share/icons/hicolor/scalable/apps" "$DESTDIR$UNITDIR"
rm -rf "$DESTDIR$APPDIR/activity_monitor"
cp -r "$SRC/activity_monitor" "$DESTDIR$APPDIR/activity_monitor"
find "$DESTDIR$APPDIR" -name __pycache__ -prune -exec rm -rf {} +
sed "s|@APPDIR@|$APPDIR|" "$SRC/packaging/activity-monitor.in" > "$D/bin/activity-monitor"
chmod 755 "$D/bin/activity-monitor"
for u in activity-monitor-collector activity-monitor; do
    sed "s|@BINDIR@|$PREFIX/bin|" "$SRC/packaging/systemd/$u.service.in" > "$DESTDIR$UNITDIR/$u.service"
done
install -m 644 "$SRC/packaging/activity-monitor.desktop" "$D/share/applications/activity-monitor.desktop"
install -m 644 "$SRC/packaging/icon.svg" "$D/share/icons/hicolor/scalable/apps/activity-monitor.svg"
UUID=activity-monitor@steptoweb7.github.io
install -d "$D/share/gnome-shell/extensions/$UUID"
install -m 644 "$SRC/gnome-extension/$UUID/"* "$D/share/gnome-shell/extensions/$UUID/"
