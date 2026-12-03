"""How the app gets your attention: a loud alarm (even when muted) and critical notifications."""
import logging
import os
import signal
import time

import gi

gi.require_version("Notify", "0.7")
from gi.repository import GLib, Notify  # noqa: E402

from . import APP_ID, APP_NAME, system  # noqa: E402

_log = logging.getLogger(__name__)


class Ringer:
    """Loops the alarm at a forced volume, then restores the user's volume and mute state."""

    def __init__(self):
        self.ringing = False
        self._gen = 0          # bumps on stop(), so a late child-exit callback can't restart the loop
        self._pid = None
        self._until = 0.0
        self._saved = None

    def start(self, seconds, volume):
        self._until = max(self._until, time.monotonic() + seconds)
        if not self.ringing:
            self.ringing = True
            self._saved = system.get_volume()
            system.set_volume(volume, muted=False)
        if self._pid is None:
            self._play(self._gen)

    def stop(self):
        self._gen += 1
        self._until = 0.0
        if self._pid is not None:
            try:
                os.kill(int(self._pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
            self._pid = None
        if self.ringing:
            self.ringing = False
            if self._saved:
                system.set_volume(*self._saved)
            self._saved = None

    def _play(self, gen):
        if gen != self._gen:
            return
        if time.monotonic() >= self._until:
            self.stop()
            return
        try:
            self._pid = GLib.spawn_async(
                ["paplay", str(system.alarm_wav())],
                flags=GLib.SpawnFlags.SEARCH_PATH | GLib.SpawnFlags.DO_NOT_REAP_CHILD)[0]
        except (GLib.Error, OSError) as e:
            _log.error("Cannot play the alarm: %s", getattr(e, "message", e))
            self.stop()
            return
        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, self._pid, self._on_exit, gen)

    def _on_exit(self, pid, _status, gen):
        GLib.spawn_close_pid(pid)
        if gen == self._gen:
            self._pid = None
            self._play(gen)


class Notifier:
    """Critical notifications (shown even in Do Not Disturb), one per kind, with an 'Open Odoo' action."""

    def __init__(self, icon_path, open_odoo):
        Notify.init(APP_NAME)
        self._icon = str(icon_path)
        self._open_odoo = open_odoo
        self._live = {}  # kind -> Notification; keeping a reference keeps its action alive

    def show(self, kind, title, body):
        self.close(kind)
        n = Notify.Notification.new(title, body, self._icon)
        n.set_urgency(Notify.Urgency.CRITICAL)
        n.set_hint("desktop-entry", GLib.Variant("s", APP_ID))
        n.add_action("open", "Open Odoo", lambda *_: self._open_odoo())
        try:
            n.show()
        except GLib.Error as e:
            _log.error("Notification failed: %s", e.message)
        self._live[kind] = n

    def close(self, *kinds):
        for kind in kinds:
            n = self._live.pop(kind, None)
            if n:
                try:
                    n.close()
                except GLib.Error:
                    pass
