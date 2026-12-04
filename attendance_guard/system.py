"""Linux desktop plumbing: Wi-Fi, volume, alarm sound, and logind / UPower / GNOME session over D-Bus."""
import functools
import logging
import math
import os
import re
import struct
import subprocess
import wave

from gi.repository import Gio, GLib

from . import APP_ID, APP_NAME
from .config import CACHE_DIR

_log = logging.getLogger(__name__)

LOGIN1 = ("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager")
UPOWER = ("org.freedesktop.UPower", "/org/freedesktop/UPower", "org.freedesktop.UPower")
GSM = ("org.gnome.SessionManager", "/org/gnome/SessionManager", "org.gnome.SessionManager")
END_DIALOG = "org.gnome.SessionManager.EndSessionDialog"
INHIBIT_REASON = "You are still checked in on Odoo"


def _run(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=5, check=True,
                          env={**os.environ, "LC_ALL": "C"}).stdout


# ---------------------------------------------------------------- Wi-Fi

def connected_ssids():
    """SSIDs of the active Wi-Fi connections. Raises OSError / SubprocessError."""
    out = _run("nmcli", "-t", "-e", "no", "-f", "active,ssid", "dev", "wifi", "list", "--rescan", "no")
    return {line[4:] for line in out.splitlines() if line.startswith("yes:")}


# ---------------------------------------------------------------- volume and sound

def parse_volume(text):
    match = re.search(r"(\d+)%", text)
    return int(match.group(1)) if match else None


def get_volume():
    """(percent, muted) of the default output, or None when PulseAudio/PipeWire is unreachable."""
    try:
        return (parse_volume(_run("pactl", "get-sink-volume", "@DEFAULT_SINK@")),
                "yes" in _run("pactl", "get-sink-mute", "@DEFAULT_SINK@"))
    except (OSError, subprocess.SubprocessError) as e:
        _log.warning("Cannot read the volume: %s", e)
        return None


def set_volume(percent, muted):
    try:
        _run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0")
        if percent is not None:
            _run("pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{percent}%")
    except (OSError, subprocess.SubprocessError) as e:
        _log.warning("Cannot set the volume: %s", e)


def alarm_wav():
    """A loud two-tone alarm, generated once: no dependency on installed sound themes."""
    path = CACHE_DIR / "alarm-v1.wav"
    if path.exists():
        return path
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    rate, frames = 44100, bytearray()
    for freq in (1760, 1320, 1760, 1320):
        n = int(rate * 0.18)
        for i in range(n):
            fade = min(1, i / 400, (n - i) / 400)  # no clicks at tone edges
            frames += struct.pack("<h", int(28000 * fade * math.sin(2 * math.pi * freq * i / rate)))
        frames += bytes(2 * int(rate * 0.06))
    tmp = path.with_suffix(".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    os.replace(tmp, path)
    return path


# ---------------------------------------------------------------- D-Bus

@functools.cache
def system_bus():
    return Gio.bus_get_sync(Gio.BusType.SYSTEM)


@functools.cache
def session_bus():
    return Gio.bus_get_sync(Gio.BusType.SESSION)


def _system_property(dest, path, iface, prop, default):
    try:
        return system_bus().call_sync(
            dest, path, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (iface, prop)),
            GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, -1, None).unpack()[0]
    except GLib.Error as e:
        _log.debug("Cannot read %s.%s: %s", iface, prop, e.message)
        return default


def lid_closed():
    return _system_property(*UPOWER, "LidIsClosed", False)


def docked():
    """True with an external monitor or dock: logind then ignores the lid (we still ring, but do not suspend)."""
    return _system_property(*LOGIN1, "Docked", False)


def suspend():
    def done(bus, result):
        try:
            bus.call_finish(result)
        except GLib.Error as e:
            _log.error("Suspend failed: %s", e.message)

    system_bus().call(*LOGIN1, "Suspend", GLib.Variant("(b)", (False,)), None,
                      Gio.DBusCallFlags.NONE, -1, None, done)


def watch_lid(callback):
    """callback(closed: bool) on every lid change."""
    def on_signal(_conn, _sender, _path, _iface, _name, params):
        changed = params.unpack()[1]
        if "LidIsClosed" in changed:
            callback(changed["LidIsClosed"])

    system_bus().signal_subscribe(UPOWER[0], "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                  UPOWER[1], None, Gio.DBusSignalFlags.NONE, on_signal)


def watch_monitors(callback):
    """callback() when a monitor is plugged or unplugged (GNOME's Mutter; logind's Docked has no change signal)."""
    session_bus().signal_subscribe("org.gnome.Mutter.DisplayConfig", "org.gnome.Mutter.DisplayConfig",
                                   "MonitorsChanged", "/org/gnome/Mutter/DisplayConfig", None,
                                   Gio.DBusSignalFlags.NONE, lambda *_: callback())


def watch_power(on_sleep, on_shutdown):
    """on_sleep(going: bool) around suspend; on_shutdown() when a shutdown/reboot starts."""
    def on_signal(_conn, _sender, _path, _iface, name, params):
        going = params.unpack()[0]
        if name == "PrepareForSleep":
            on_sleep(going)
        elif name == "PrepareForShutdown" and going:
            on_shutdown()

    system_bus().signal_subscribe(LOGIN1[0], LOGIN1[2], None, LOGIN1[1], None,
                                  Gio.DBusSignalFlags.NONE, on_signal)


class LogindInhibitor:
    """A logind inhibitor lock, held as a file descriptor.

    what='handle-lid-switch', mode='block': the lid no longer suspends; we decide when.
    what='sleep:shutdown', mode='delay': up to InhibitDelayMaxSec to ring before going down.
    """

    def __init__(self, what, mode):
        self.what, self.mode, self._fd = what, mode, None

    @property
    def held(self):
        return self._fd is not None

    def set(self, on):
        if on and self._fd is None:
            try:
                result, fds = system_bus().call_with_unix_fd_list_sync(
                    *LOGIN1, "Inhibit", GLib.Variant("(ssss)", (self.what, APP_NAME, INHIBIT_REASON, self.mode)),
                    GLib.VariantType("(h)"), Gio.DBusCallFlags.NONE, -1, None, None)
                self._fd = fds.get(result.unpack()[0])
                _log.debug("Holding %s inhibitor (%s)", self.what, self.mode)
            except GLib.Error as e:
                _log.error("Cannot inhibit %s: %s", self.what, e.message)
        elif not on and self._fd is not None:
            os.close(self._fd)
            self._fd = None
            _log.debug("Released %s inhibitor", self.what)


class SessionInhibitor:
    """Lists the app in GNOME's logout/shutdown dialog, with our reason, and stops its auto-countdown."""

    _LOGOUT = 1  # GsmInhibitorFlag

    def __init__(self):
        self._cookie = None

    def set(self, on):
        try:
            if on and self._cookie is None:
                self._cookie = session_bus().call_sync(
                    *GSM, "Inhibit", GLib.Variant("(susu)", (APP_ID, 0, INHIBIT_REASON, self._LOGOUT)),
                    GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, -1, None).unpack()[0]
            elif not on and self._cookie is not None:
                cookie, self._cookie = self._cookie, None
                session_bus().call_sync(*GSM, "Uninhibit", GLib.Variant("(u)", (cookie,)), None,
                                        Gio.DBusCallFlags.NONE, -1, None)
        except GLib.Error as e:
            _log.error("GNOME session inhibit failed: %s", e.message)


class EndSessionWatcher:
    """Sees GNOME's logout/shutdown/restart dialog open and close, through a session-bus monitor.

    callback(member, body) runs on the main loop: member is 'Open' (body: type, 0 logout,
    1 shutdown, 2 restart) or one of the dialog's signals ('Canceled', 'Closed', 'Confirmed...').
    """

    _RULES = [f"type='method_call',interface='{END_DIALOG}',member='Open'",
              f"type='signal',interface='{END_DIALOG}'"]

    def __init__(self, callback):
        self._callback = callback
        self._conn = None

    def start(self):
        try:
            conn = Gio.DBusConnection.new_for_address_sync(
                Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
                Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
            conn.add_filter(self._filter)
            conn.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus.Monitoring",
                           "BecomeMonitor", GLib.Variant("(asu)", (self._RULES, 0)), None,
                           Gio.DBusCallFlags.NONE, -1, None)
        except GLib.Error as e:
            _log.warning("Logout dialog detection unavailable: %s", e.message)
            return False
        self._conn = conn
        return True

    def _filter(self, _conn, msg, incoming):
        # Runs in the GDBus thread. Drop all monitored traffic: a monitor that replies gets disconnected.
        if not incoming or msg.get_message_type() not in (Gio.DBusMessageType.METHOD_CALL,
                                                          Gio.DBusMessageType.SIGNAL):
            return msg
        if msg.get_interface() == END_DIALOG:
            GLib.idle_add(self._dispatch, msg.get_member(), msg.get_body())
        return None

    def _dispatch(self, member, body):
        self._callback(member, body)
        return False
