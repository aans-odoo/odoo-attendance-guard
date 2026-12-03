"""Desktop integration (XDG): app-grid launcher, icon and start-at-login entry."""
import shutil
from pathlib import Path

from . import APP_ID, APP_NAME
from .config import CONFIG_HOME, DATA_HOME

PACKAGE_DIR = Path(__file__).resolve().parent
SCRIPT = PACKAGE_DIR.parent / "attendance-guard"
ICON_FILE = PACKAGE_DIR / "icons" / f"{APP_ID}.svg"
LAUNCHER = DATA_HOME / "applications" / f"{APP_ID}.desktop"
ICON = DATA_HOME / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
AUTOSTART = CONFIG_HOME / "autostart" / f"{APP_ID}.desktop"


def entry(background=False):
    args = " --background" if background else ""
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        f"Name={APP_NAME}",
        "Comment=Odoo check-in status in the top bar, with check-in/out alarms",
        f'Exec=/usr/bin/python3 "{SCRIPT}"{args}',
        f"Icon={APP_ID}",
        f"StartupWMClass={APP_ID}",
        "Terminal=false",
        "Categories=Office;",
        "Keywords=odoo;attendance;check in;check out;",
        "X-GNOME-Autostart-enabled=true",
        "",
    ])


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def autostart_enabled():
    return AUTOSTART.exists()


def set_autostart(on):
    if on:
        _write(AUTOSTART, entry(background=True))
    else:
        AUTOSTART.unlink(missing_ok=True)


def install():
    """First install: launcher, icon, start at login. Update: refresh them, keep the start-at-login choice."""
    first_install = not LAUNCHER.exists()
    _write(LAUNCHER, entry())
    ICON.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ICON_FILE, ICON)
    if first_install or autostart_enabled():
        set_autostart(True)  # also rewrites Exec= with this copy's path


def uninstall():
    for path in (LAUNCHER, ICON, AUTOSTART):
        path.unlink(missing_ok=True)
