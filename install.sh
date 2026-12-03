#!/usr/bin/env bash
# Install (or update) Attendance Guard for the current user.
#   ./install.sh              install / update, then start it
#   ./install.sh --uninstall  stop it and remove the app, launcher, autostart, settings and API key
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="${XDG_DATA_HOME:-$HOME/.local/share}/attendance-guard"
APP="$DEST/attendance-guard"
DEPS=(python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 gir1.2-secret-1 gir1.2-notify-0.7
      pulseaudio-utils network-manager gnome-shell-extension-appindicator)

say() { printf '\033[1;32m›\033[0m %s\n' "$*"; }

stop_running() {
    pkill -f "attendance-guard( |$)" 2>/dev/null || true
    pkill -f "odoo-attendance-guard/app.py" 2>/dev/null || true  # pre-1.0 single-file version
}

if [[ "${1:-}" == "--uninstall" ]]; then
    stop_running
    [[ -x "$APP" ]] && "$APP" --uninstall
    rm -rf "$DEST"
    say "Attendance Guard removed."
    exit 0
fi

missing=()
for pkg in "${DEPS[@]}"; do
    dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed" || missing+=("$pkg")
done
if ((${#missing[@]})); then
    say "Installing missing packages: ${missing[*]}"
    sudo apt-get install -y "${missing[@]}"
fi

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
