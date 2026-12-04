#!/usr/bin/env bash
# Install (or update) Attendance Guard for the current user.
#
#   From the web:      wget -qO- https://raw.githubusercontent.com/aans-odoo/odoo-attendance-guard/main/install.sh | bash
#   From a checkout:   ./install.sh
#   Uninstall:         add "--uninstall"   (web: ... | bash -s -- --uninstall)
#   The app's "Update now" button runs the latest copy of this script the same way as the web command.
#
# Everything lives in main(), called on the last line, so a partially downloaded script never runs.
set -euo pipefail

REPO="aans-odoo/odoo-attendance-guard"
BRANCH="${ATTENDANCE_GUARD_BRANCH:-main}"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/attendance-guard"
APP="$DEST/attendance-guard"
DEPS=(python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 gir1.2-secret-1 gir1.2-notify-0.7
      pulseaudio-utils network-manager gnome-shell-extension-appindicator)
TMP=""

say() { printf '\033[1;32m›\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m✗\033[0m %s\n' "$*" >&2; exit 1; }
cleanup() { [[ -n "$TMP" ]] && rm -rf "$TMP"; return 0; }

stop_running() {
    local running="attendance-guard( |$)" i
    pkill -f "$running" 2>/dev/null || true
    pkill -f "odoo-attendance-guard/app.py" 2>/dev/null || true  # pre-1.0 single-file version
    # Wait for a clean exit (it releases its inhibitor locks): a new copy started while the old one
    # still owns the app's D-Bus name would just hand over to it and quit.
    for i in {1..50}; do
        pgrep -f "$running" >/dev/null || return 0
        sleep 0.1
    done
    pkill -KILL -f "$running" 2>/dev/null || true
}

# Folder holding attendance_guard/: this checkout, or a fresh download when the script is piped from the web.
find_source() {
    local here
    here="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" && pwd)"
    if [[ -d "$here/attendance_guard" ]]; then
        SRC="$here"
        return
    fi
    local url="https://github.com/$REPO/archive/refs/heads/$BRANCH.tar.gz"
    TMP="$(mktemp -d)"
    say "Downloading $url"
    if command -v curl >/dev/null; then
        curl -fsSL "$url"
    elif command -v wget >/dev/null; then
        wget -qO- "$url"
    else
        die "Need curl or wget to download the app."
    fi | tar -xz -C "$TMP" --strip-components=1
    [[ -d "$TMP/attendance_guard" ]] || die "Download did not contain the app."
    SRC="$TMP"
}

install_deps() {
    local missing=() pkg
    for pkg in "${DEPS[@]}"; do
        dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed" || missing+=("$pkg")
    done
    if ((${#missing[@]})); then
        say "Installing missing packages: ${missing[*]}"
        if { : >/dev/tty; } 2>/dev/null; then
            sudo apt-get install -y "${missing[@]}"
        elif command -v pkexec >/dev/null; then  # no terminal (update from the app): graphical password prompt
            pkexec apt-get install -y "${missing[@]}"
        else
            die "Missing packages: ${missing[*]}. Install them with: sudo apt-get install ${missing[*]}"
        fi
    fi
}

uninstall() {
    stop_running
    if [[ -x "$APP" ]]; then
        "$APP" --uninstall
    fi
    rm -rf "$DEST"
    say "Attendance Guard removed."
}

install() {
    find_source
    install_deps

    say "Copying the app to $DEST"
    stop_running
    rm -rf "$DEST"
    mkdir -p "$DEST"
    cp -r "$SRC/attendance-guard" "$SRC/attendance_guard" "$DEST/"
    find "$DEST" -name __pycache__ -prune -exec rm -rf {} +

    say "Adding the app-grid launcher and start-at-login entry"
    "$APP" --install

    say "Starting Attendance Guard"
    setsid "$APP" >/dev/null 2>&1 < /dev/null &
    say "Done. Look for the dot in the top-right corner."
}

main() {
    trap cleanup EXIT
    case "${1:-}" in
        "") install ;;
        --uninstall) uninstall ;;
        *) die "Unknown option: $1 (use --uninstall, or nothing to install)" ;;
    esac
}

main "$@"
