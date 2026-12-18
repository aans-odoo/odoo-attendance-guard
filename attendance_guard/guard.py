"""The app: polls Odoo, applies the alert rules, drives the alarms and the top-bar indicator."""
import logging
import signal
import subprocess
import threading
import time
from datetime import date, datetime

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3 as AppIndicator  # noqa: E402
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, config, desktop, odoo_client, rules, system, updates  # noqa: E402
from .alerts import Notifier, Ringer  # noqa: E402
from .theme import APP_ICON, ICON_DIR, ICON_NAMES, STATE_TEXT, fmt_duration, load_css  # noqa: E402
from .window import Window  # noqa: E402

_log = logging.getLogger(__name__)

POLL_SECONDS = 60              # Wi-Fi check, and Odoo while a reminder or alarm depends on it
LAZY_POLL_SECONDS = 3600       # Odoo the rest of the time: only the top-bar dot depends on it
RETRY_SECONDS = 300            # Odoo when the status is unknown (offline, keyring locked...)
LID_VERIFY_SECONDS = 5         # lid closed: wait this long at most for a fresh status before ringing
RESUME_REFRESH_SECONDS = 8     # let the network come back after resume
DIALOG_WARNED_SECONDS = 180    # already rang in GNOME's dialog: don't ring again at shutdown
REMINDER_SLACK_SECONDS = 5     # polls are 60 s apart; don't skip a 2-minute reminder by a hair
REMINDER_BEEP_SECONDS = 2
MAX_EVENTS = 7
ALERT_KINDS = ("left", "lid", "session", "sleep", "shutdown")
UPDATE_FIRST_CHECK_SECONDS = 30   # after startup, once the network is up
UPDATE_CHECK_SECONDS = 6 * 3600
UPDATE_BLINKS = 8                 # the top-bar badge blinks when an update is found
UPDATE_BLINK_MS = 400


class GuardApp(Gtk.Application):
    def __init__(self, background=False):
        super().__init__(application_id=APP_ID)
        self.background = background
        self.cfg = config.Config.load()
        self.key = ""
        self.key_locked = False               # a key is stored, but in a locked keyring
        self.user = None                      # (uid, name) of the key owner
        self.status = odoo_client.Status()
        self.on_wifi = False
        self.synced = None
        self.busy = False
        self.events = []                      # [(datetime, text, level)] newest first, for the Activity card
        self.window = None
        self.update_version = ""              # newer version available on GitHub, or ""
        self.update_busy = False              # checking or updating
        self.update_note = ""                 # result of the last check or update, for the window
        self.update_error = ""                # why the last update failed, or ""
        self._waiters = []
        self._again = False                   # fetch again when the current fetch ends: its answer may be stale
        self._fetched_at = float("-inf")      # monotonic time of the last Odoo fetch
        self._blinks = 0                      # update badge blinks left
        self._paused_on = None
        self._last_reminder = 0.0
        self._dialog_warned_at = 0.0
        self._suspending = False
        self._lid_timer = None
        self._lid_verify = None
        self.ringer = Ringer()
        self._lid_lock = system.LogindInhibitor("handle-lid-switch", "block")
        self._sleep_lock = system.LogindInhibitor("sleep:shutdown", "delay")
        self._session_lock = system.SessionInhibitor()
        self._end_session = system.EndSessionWatcher(self._on_end_session)

    # ------------------------------------------------------------ lifecycle

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()
        load_css()
        self._load_key()
        self.notifier = Notifier(APP_ICON, self.open_odoo)
        self._build_indicator()
        system.watch_lid(self._on_lid)
        system.watch_monitors(self._check_undocked)
        system.watch_power(self._on_prepare_sleep, self._on_prepare_shutdown)
        self._end_session.start()
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self.quit_all)
        GLib.timeout_add_seconds(POLL_SECONDS, self._tick)
        self.refresh()
        if updates.installed():
            GLib.timeout_add_seconds(UPDATE_FIRST_CHECK_SECONDS, lambda: self.check_updates() and False)
            GLib.timeout_add_seconds(UPDATE_CHECK_SECONDS, self.check_updates)
        if not self.key and not self.key_locked:
            self.background = False  # first run: open the window to ask for the key
        _log.info("Started (%s)", "API key loaded" if self.key else
                  "keyring locked, waiting for it" if self.key_locked else "no API key yet")

    def do_activate(self):
        if self.background:
            self.background = False
            return
        if not self.window:
            self.window = Window(self)
        self.window.show_all()
        self.window.present()
        if not self.busy:
            self.refresh()  # polls are lazy at times: show a fresh status

    def quit_all(self, *_):
        if self.window:
            self.window.flush_save()
        self.ringer.stop()
        self._set_locks(False)
        self.quit()
        return False

    # ------------------------------------------------------------ polling

    def _tick(self):
        """Every minute: Wi-Fi always, Odoo only when due (often while it matters, rarely otherwise)."""
        if not self.key and self._load_key():
            self.refresh()
            return True
        now = datetime.now().astimezone()
        if not self.paused() and rules.needs_fast_poll(self.cfg, now, self.status, self.on_wifi):
            every = POLL_SECONDS
        else:
            every = RETRY_SECONDS if self.status.checked_in is None else LAZY_POLL_SECONDS
        self.refresh(odoo=time.monotonic() - self._fetched_at >= every - REMINDER_SLACK_SECONDS)
        return True  # keep the GLib timer

    def refresh(self, then=None, odoo=True):
        """Fetch Wi-Fi, and attendance when odoo, in a worker thread.

        then() runs on the main loop after a fetch of attendance that started after this call.
        """
        if then:
            self._waiters.append(then)
        if self.busy:
            self._again = self._again or odoo or bool(then)
            return
        odoo = odoo or bool(self._waiters)
        self.busy, self._again = True, False
        if odoo:
            self._fetched_at = time.monotonic()
        no_key = "Keyring locked: type your password (lock screen) to unlock it" if self.key_locked \
            else "Add your API key in Settings"
        threading.Thread(target=self._fetch, args=(self.cfg, self.key, self.user, odoo, no_key),
                         daemon=True).start()

    def _fetch(self, cfg, key, user, odoo, no_key):
        try:
            on_wifi = cfg.ssid in system.connected_ssids()
        except (OSError, subprocess.SubprocessError) as e:
            _log.debug("Wi-Fi check failed: %s", e)
            on_wifi = False
        if not odoo:
            status = None
        elif key:
            user, status = odoo_client.check(cfg, key, user)
        else:
            status = odoo_client.Status(error=no_key)
        GLib.idle_add(self._apply, cfg, key, on_wifi, status, user)

    def _apply(self, cfg, key, on_wifi, status, user):
        self.busy = False
        # Settings changed, or someone needs an answer newer than this one, or the Wi-Fi changed
        # and the alerts must see the current attendance: fetch again.
        if (cfg, key) != (self.cfg, self.key) or self._again or (status is None and on_wifi != self.on_wifi):
            self.refresh()
            return False
        now = datetime.now().astimezone()
        if status is None:  # Wi-Fi only
            status, user = self.status, self.user
            status.advance(now)
        prev, left_office = self.status, self.on_wifi and not on_wifi
        self.status, self.on_wifi, self.user = status, on_wifi, user
        if status.error and status.error != prev.error:
            _log.warning("Status unknown: %s", status.error)
        if status.checked_in is not None:
            self.synced = now
            if prev.checked_in is not None and prev.checked_in != status.checked_in:
                self.log(STATE_TEXT[status.checked_in], "ok")
        if status.checked_in:
            self.notifier.close("morning")
            if left_office and cfg.left_wifi_notice and now.weekday() in cfg.workdays:
                self.notifier.show("left", "You left the office still checked in",
                                   f"You are no longer on the {cfg.ssid} Wi-Fi and you did not check out.")
                self.log("Left office Wi-Fi while checked in", "alert")
        elif status.checked_in is False:
            self.notifier.close(*ALERT_KINDS)
        self.sync_locks(now)
        self._check_undocked()  # ponytail: backstop in case MonitorsChanged was missed, 60 s late at worst
        self._maybe_remind(now)
        self.update_ui()
        waiters, self._waiters = self._waiters, []
        for callback in waiters:
            callback()
        return False

    # ------------------------------------------------------------ rules

    def paused(self):
        return self._paused_on == date.today()

    def armed(self, now=None):
        now = now or datetime.now().astimezone()
        return bool(self.key) and not self.paused() and rules.departure_armed(self.cfg, now, self.status, self.on_wifi)

    def sync_locks(self, now=None):
        armed = self.armed(now)
        self._lid_lock.set(armed and self.cfg.lid_alarm)
        self._sleep_lock.set(armed and self.cfg.session_alarm and not self._suspending)
        self._session_lock.set(armed and self.cfg.session_alarm)

    def _set_locks(self, on):
        for lock in (self._lid_lock, self._sleep_lock, self._session_lock):
            lock.set(on)

    def _maybe_remind(self, now):
        if self.paused() or not rules.needs_checkin_reminder(self.cfg, now, self.status, self.on_wifi):
            return
        if time.monotonic() - self._last_reminder < self.cfg.remind_every_min * 60 - REMINDER_SLACK_SECONDS:
            return
        self._last_reminder = time.monotonic()
        self.notifier.show("morning", "You are not checked in",
                           f"You are on the {self.cfg.ssid} Wi-Fi. Check in on Odoo.")
        if self.cfg.morning_beep:
            self.ringer.start(REMINDER_BEEP_SECONDS, self.cfg.alert_volume)
        self.log("Check-in reminder", "warn")

    def _alarm(self, kind, title, body):
        self.notifier.show(kind, title, body)
        self.ringer.start(self.cfg.ring_seconds, self.cfg.alert_volume)
        self.log(title, "alert")

    # ------------------------------------------------------------ lid

    def _on_lid(self, closed):
        if not closed:
            self._cancel_lid_verify()
            self._cancel_lid_timer()
            if self.ringer.ringing:
                self.ringer.stop()
                self.log("Lid opened, alarm stopped")
            return
        if not self._lid_lock.held or self._lid_verify:
            return
        # Ask Odoo first: you may have checked out a moment ago. Ring anyway if it is slow to answer.
        self._lid_verify = GLib.timeout_add_seconds(LID_VERIFY_SECONDS, self._lid_ring)
        self.refresh(self._lid_checked)

    def _check_undocked(self):
        """Monitor unplugged while the lid is closed: logind would suspend now, but our lid lock blocks it."""
        if (self._lid_lock.held and not self._lid_timer and not self._lid_verify and not self._suspending
                and system.lid_closed() and not system.docked()):
            self._on_lid(True)

    def _lid_ring(self):
        self._lid_verify = None
        if not self._lid_timer:
            self._alarm("lid", "Lid closed, but you are still checked in!", "Open the lid and check out on Odoo.")
            self._lid_timer = GLib.timeout_add_seconds(self.cfg.ring_seconds, self._lid_done)
        return False

    def _lid_checked(self):
        if not (self._lid_verify or self._lid_timer):
            return  # lid opened meanwhile
        if self.status.checked_in is False:  # checked out: no ring, just suspend as logind would
            self._cancel_lid_verify()
            self._cancel_lid_timer()
            self._lid_done()
        elif self._lid_verify:
            self._cancel_lid_verify()
            self._lid_ring()

    def _cancel_lid_verify(self):
        if self._lid_verify:
            GLib.source_remove(self._lid_verify)
            self._lid_verify = None

    def _cancel_lid_timer(self):
        if self._lid_timer:
            GLib.source_remove(self._lid_timer)
            self._lid_timer = None

    def _lid_done(self):
        self._lid_timer = None
        self.ringer.stop()
        if system.lid_closed() and not system.docked():
            # We blocked logind's lid handling, so suspend ourselves, without a second ring.
            self._suspending = True
            self._sleep_lock.set(False)
            system.suspend()
        return False

    # ------------------------------------------------------------ sleep / shutdown / logout

    def _on_prepare_sleep(self, going):
        if not going:
            self._suspending = False
            GLib.timeout_add_seconds(RESUME_REFRESH_SECONDS, lambda: self.refresh() and False)
            return
        if self._suspending or not self._sleep_lock.held:
            self._sleep_lock.set(False)
            return
        self._alarm("sleep", "Suspending, but you are still checked in!", "You did not check out on Odoo.")
        GLib.timeout_add_seconds(self.cfg.ring_seconds, self._release_sleep)

    def _on_prepare_shutdown(self):
        if not self._sleep_lock.held:
            return
        if time.monotonic() - self._dialog_warned_at < DIALOG_WARNED_SECONDS:
            self._sleep_lock.set(False)
            return
        self._alarm("shutdown", "Shutting down, but you are still checked in!", "You did not check out on Odoo.")
        GLib.timeout_add_seconds(self.cfg.ring_seconds, self._release_sleep)

    def _release_sleep(self):
        self.ringer.stop()
        self._sleep_lock.set(False)
        return False

    def _on_end_session(self, member, body):
        if member == "Open" and self.cfg.session_alarm and self.armed():
            kind = body.unpack()[0] if body else -1
            action = {0: "log out", 1: "shut down", 2: "restart"}.get(kind, "leave")
            self._dialog_warned_at = time.monotonic()
            self._alarm("session", "You are still checked in!", f"Check out on Odoo before you {action}.")
        elif member in ("Canceled", "Closed") and self.ringer.ringing and not self._lid_timer:
            self.ringer.stop()

    # ------------------------------------------------------------ top-bar indicator

    def _build_indicator(self):
        self.indicator = AppIndicator.Indicator.new(
            APP_ID, ICON_NAMES[None], AppIndicator.IndicatorCategory.APPLICATION_STATUS)
        self.indicator.set_icon_theme_path(str(ICON_DIR))
        self.indicator.set_title(APP_NAME)
        self.indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        menu = Gtk.Menu()
        self._m_status = Gtk.MenuItem(label="Loading…", sensitive=False)
        self._m_wifi = Gtk.MenuItem(label="", sensitive=False)
        self._m_pause = Gtk.CheckMenuItem(label="Pause alerts for today")
        self._m_pause.connect("toggled", self._on_pause_toggled)
        self._m_update = Gtk.MenuItem(label="", no_show_all=True)
        self._m_update.connect("activate", lambda *_: self.activate())
        self._m_update_sep = Gtk.SeparatorMenuItem(no_show_all=True)
        items = [self._m_update, self._m_update_sep, self._m_status, self._m_wifi, Gtk.SeparatorMenuItem(),
                 ("Open Odoo", lambda *_: self.open_odoo()),
                 ("Refresh now", lambda *_: self.refresh()),
                 self._m_pause, Gtk.SeparatorMenuItem(),
                 ("Settings…", lambda *_: self.activate()),
                 ("Quit", self.quit_all)]
        for item in items:
            if isinstance(item, tuple):
                text, callback = item
                item = Gtk.MenuItem(label=text)
                item.connect("activate", callback)
            menu.append(item)
        menu.show_all()
        self.indicator.set_menu(menu)

    def _on_pause_toggled(self, item):
        self._paused_on = date.today() if item.get_active() else None
        if self._paused_on:
            self.ringer.stop()
            self.notifier.close("morning")
        self.log("Alerts paused for today" if self._paused_on else "Alerts resumed")
        self.sync_locks()
        self.update_ui()

    def status_line(self):
        st = self.status
        if st.checked_in is None:
            return f"Status unknown: {st.error}" if st.error else "Status unknown"
        since = f" since {st.since:%H:%M}" if st.since else ""
        return f"{STATE_TEXT[st.checked_in]}{since} · {fmt_duration(st.worked)} today"

    def update_ui(self):
        state = self.status.checked_in
        self._m_status.set_label(self.status_line()[:90])
        self._m_wifi.set_label(f"{'On' if self.on_wifi else 'Not on'} {self.cfg.ssid} Wi-Fi")
        self._m_update.set_label(f"⬆  Update available: version {self.update_version}")
        self._m_update.set_visible(bool(self.update_version))
        self._m_update_sep.set_visible(bool(self.update_version))
        self._set_icon()
        if self._m_pause.get_active() != self.paused():  # day rolled over, or changed elsewhere
            self._m_pause.handler_block_by_func(self._on_pause_toggled)
            self._m_pause.set_active(self.paused())
            self._m_pause.handler_unblock_by_func(self._on_pause_toggled)
        if self.window:
            self.window.render()

    def _set_icon(self):
        """The status dot, with a badge while an update is available (blinking just after it is found)."""
        state = self.status.checked_in
        badge = bool(self.update_version) and self._blinks % 2 == 0
        self.indicator.set_icon_full(ICON_NAMES[state] + ("-update" if badge else ""),
                                     STATE_TEXT[state] + (", update available" if self.update_version else ""))

    def _blink(self):
        self._blinks -= 1
        self._set_icon()
        return self._blinks > 0

    def open_odoo(self):
        try:
            Gio.AppInfo.launch_default_for_uri(config.check_url(self.cfg.url) + "/odoo", None)
        except GLib.Error as e:
            _log.error("Cannot open the browser: %s", e.message)

    def log(self, text, level="info"):
        """Record an event for the Activity card (level: info | ok | warn | alert) and the log."""
        self.events.insert(0, (datetime.now(), text, level))
        del self.events[MAX_EVENTS:]
        _log.log(logging.WARNING if level == "alert" else logging.INFO, text)
        if self.window:
            self.window.render_events()

    # ------------------------------------------------------------ settings

    def _load_key(self):
        """Read the API key from the keyring (retried every minute while missing). True if loaded."""
        was_locked = self.key_locked
        try:
            key, self.key_locked = config.load_key()
        except GLib.Error as e:
            text = f"Keyring unavailable: {e.message}"
            if not self.events or self.events[0][1] != text:  # not again every minute
                self.log(text, "alert")
            return False
        if self.key_locked and not was_locked:
            self.log("Keyring locked: the API key loads once you type your password", "warn")
        if key:
            self.key, self.user = key, None
            if was_locked:
                self.log("Keyring unlocked, API key loaded", "ok")
        if self.window and was_locked != self.key_locked:
            self.window.render()
        return bool(key)

    def apply_settings(self, cfg, key, autostart):
        """Store and apply settings. Raises GLib.Error / OSError if storage fails."""
        if key:
            config.save_key(key)
            self.key, self.user, self.key_locked = key, None, False
        cfg.save()
        self.cfg = cfg
        desktop.set_autostart(autostart)
        self._last_reminder = 0.0
        self.sync_locks()
        self.refresh()

    def remove_key(self):
        config.delete_key()
        self.key, self.user, self.key_locked = "", None, False
        self.log("API key removed")
        self.refresh()

    # ------------------------------------------------------------ updates

    def check_updates(self):
        """Look for a newer version in a worker thread (also the GLib timer callback)."""
        if updates.installed() and not self.update_busy:
            self.update_busy = True
            self.update_note = "Checking for updates…"
            self.update_ui()
            threading.Thread(target=self._fetch_update, daemon=True).start()
        return True  # keep the GLib timer

    def _fetch_update(self):
        try:
            version, error = updates.latest_version(), ""
        except updates.UpdateError as e:
            version, error = "", str(e)
        GLib.idle_add(self._apply_update_check, version, error)

    def _apply_update_check(self, version, error):
        self.update_busy = False
        if error:
            _log.info("Update check failed: %s", error)
            self.update_note = f"Could not check for updates: {error}"
        else:
            try:
                newer = updates.is_newer(version)
            except ValueError:
                newer = False
            if newer and version != self.update_version:
                self.log(f"Version {version} is available")
                self.notifier.show("update", f"{APP_NAME} {version} is available",
                                   "Update in one click. Your settings and API key are kept.",
                                   ("Update now", self._update_from_notification), critical=False)
                if not self._blinks:
                    GLib.timeout_add(UPDATE_BLINK_MS, self._blink)
                self._blinks = UPDATE_BLINKS
            self.update_version = version if newer else ""
            self.update_error = ""
            self.update_note = (f"Version {version} is available" if newer
                                else f"Up to date · checked {datetime.now():%H:%M}")
        self.update_ui()
        return False

    def _update_from_notification(self):
        self.activate()  # show the progress, and the reason if it fails
        self.install_update()

    def install_update(self):
        """Run the installer in a worker thread. On success it restarts the app on the new version."""
        if self.update_busy or not self.update_version:
            return
        self.update_busy, self.update_error = True, ""
        self.update_note = f"Updating to version {self.update_version}…"
        self.log(self.update_note)
        if self.window:
            self.window.flush_save()
        self.update_ui()

        def work():
            try:
                updates.run_installer()
                error = ""
            except updates.UpdateError as e:
                error = str(e)
            except OSError as e:
                error = f"Cannot run the installer: {e}"
            GLib.idle_add(done, error)

        def done(error):
            self.update_busy = False
            if error:
                self.update_error = error
                self.update_note = f"Update failed: {error}"
                self.log("Update failed", "alert")
            else:  # installer finished but did not restart us (should not happen): look again
                self.update_note = "Installer finished. Restart the app to use the new version."
            self.update_ui()
            return False

        threading.Thread(target=work, daemon=True).start()
