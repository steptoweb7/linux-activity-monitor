#!/bin/bash
# Builds release artifacts into dist/: source tarball (+ stable-named copy) and the noarch RPM.
# Run from a git checkout with a clean, committed tree.   usage: packaging/build-release.sh
set -euo pipefail
cd "$(dirname "$0")/.."
VERSION=$(python3 -c "import re;print(re.search(r'__version__ = \"(.+?)\"', open('activity_monitor/__init__.py').read()).group(1))")
rm -rf dist; mkdir -p dist
git archive --format=tar.gz --prefix="activity-monitor-$VERSION/" -o "dist/activity-monitor-$VERSION.tar.gz" HEAD
cp "dist/activity-monitor-$VERSION.tar.gz" dist/activity-monitor.tar.gz
if command -v rpmbuild >/dev/null; then
    TOP=$(mktemp -d)
    mkdir -p "$TOP"/{SOURCES,SPECS}
    cp "dist/activity-monitor-$VERSION.tar.gz" "$TOP/SOURCES/"
    cp packaging/activity-monitor.spec "$TOP/SPECS/"
    rpmbuild --define "_topdir $TOP" -bb "$TOP/SPECS/activity-monitor.spec" >/dev/null
    cp "$TOP"/RPMS/noarch/*.rpm dist/
    cp "$TOP"/RPMS/noarch/*.rpm dist/activity-monitor.noarch.rpm
    rm -rf "$TOP"
fi
(cd dist && sha256sum * > SHA256SUMS)
ls -l dist
