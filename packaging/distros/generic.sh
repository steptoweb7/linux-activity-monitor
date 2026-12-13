# Fallback for distributions without a dedicated module. Sourced by install.sh.
DISTRO_NAME="your distribution"
distro_install_deps() {
    echo "No automatic dependency installation for this distribution yet."
    echo "Install these with your package manager, then re-run with --no-deps:"
    echo "  Python 3, PySide6 (Qt for Python 6), systemd, libX11, libXScreenSaver"
    echo "To add support, see CONTRIBUTING.md (packaging/distros/)."
}
