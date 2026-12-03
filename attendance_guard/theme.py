"""Colors, labels and the stylesheet shared by the window and the top-bar indicator."""
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from .desktop import ICON_FILE, PACKAGE_DIR  # noqa: E402

ICON_DIR = PACKAGE_DIR / "icons"   # also the indicator's icon theme path
APP_ICON = ICON_FILE
COLORS = {True: "#5ad07a", False: "#ff5f52", None: "#8e8e93"}  # keyed by Status.checked_in
WARN_COLOR = "#f5b94c"
ICON_NAMES = {True: "aag-in", False: "aag-out", None: "aag-unknown"}
STATE_TEXT = {True: "Checked in", False: "Checked out", None: "Unknown"}


def rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5))


def fmt_duration(td):
    minutes = int(td.total_seconds() // 60)
    return f"{minutes // 60}h {minutes % 60:02d}m"


def load_css():
    Gtk.Settings.get_default().props.gtk_application_prefer_dark_theme = True
    provider = Gtk.CssProvider()
    provider.load_from_path(str(PACKAGE_DIR / "style.css"))
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
