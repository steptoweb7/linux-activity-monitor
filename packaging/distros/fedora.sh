# Fedora (and derivatives that use dnf). Sourced by install.sh.
DISTRO_NAME="Fedora"
distro_install_deps() {
    sudo dnf install -y python3 python3-pyside6 libX11 libXScreenSaver systemd
}
