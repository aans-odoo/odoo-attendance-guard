"""Command line: run the app, or install / uninstall its desktop integration."""
import argparse
import logging
import sys

from . import APP_ID, APP_NAME, __version__


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="attendance-guard", description=f"{APP_NAME}: Odoo check-in status and check-in/out alarms.")
    parser.add_argument("--background", action="store_true", help="start in the top bar without opening the window")
    parser.add_argument("--debug", action="store_true", help="verbose logs")
    parser.add_argument("--install", action="store_true", help="add the app-grid launcher and start at login")
    parser.add_argument("--uninstall", action="store_true",
                        help="remove the launcher, autostart, settings and the stored API key")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.install:
        from . import desktop
        desktop.install()
        print(f"Installed: launcher {desktop.LAUNCHER}, start at login {desktop.AUTOSTART}")
        return 0
    if args.uninstall:
        from . import config, desktop
        desktop.uninstall()
        config.forget_everything()
        print("Removed launcher, autostart, settings and the stored API key.")
        return 0

    from gi.repository import GLib
    GLib.set_prgname(APP_ID)  # window class matches the .desktop file, so the dock shows the right icon
    from .guard import GuardApp
    return GuardApp(background=args.background).run(sys.argv[:1])
