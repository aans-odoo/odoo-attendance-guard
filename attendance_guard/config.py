"""User settings (a 0600 JSON file) and the API key (GNOME Keyring)."""
import json
import logging
import os
import re
import shutil
from dataclasses import asdict, dataclass, field
from datetime import time as dtime
from pathlib import Path
from urllib.parse import urlsplit

import gi

gi.require_version("Secret", "1")
from gi.repository import GLib, Secret  # noqa: E402

_log = logging.getLogger(__name__)


def _xdg(var, default):
    return Path(os.environ.get(var) or Path.home() / default)


CONFIG_HOME = _xdg("XDG_CONFIG_HOME", ".config")
DATA_HOME = _xdg("XDG_DATA_HOME", ".local/share")
CACHE_HOME = _xdg("XDG_CACHE_HOME", ".cache")
CONFIG_DIR = CONFIG_HOME / "odoo-attendance-guard"
CACHE_DIR = CACHE_HOME / "odoo-attendance-guard"
CONFIG_FILE = CONFIG_DIR / "config.json"

# Below logind's InhibitDelayMaxSec (30 s by default), so a sleep/shutdown ring is never cut off.
MAX_RING_SECONDS = 25
# Odoo's key format (odoo/tools/api_key.py). Matching it exactly means a half-typed key is never stored.
_API_KEY = re.compile(r"(ro_)?[0-9a-f]{40}(_oak)?")
_DB_NAME = re.compile(r"[\w.-]*")


def parse_hm(value):
    """'HH:MM' (24 h) -> datetime.time. Raises ValueError."""
    hours, minutes = value.strip().split(":")
    return dtime(int(hours), int(minutes))


def check_url(url):
    """Return the normalized base URL, or raise ValueError. HTTPS only (plain HTTP for localhost)."""
    parts = urlsplit(url.strip())
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ValueError("URL must start with https://")
    if not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("URL must be a plain address, like https://www.odoo.com")
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


def is_api_key(key):
    return bool(_API_KEY.fullmatch(key))


@dataclass
class Config:
    url: str = "https://www.odoo.com"
    database: str = ""
    ssid: str = "Odoo"
    arrive_start: str = "09:00"
    arrive_end: str = "11:00"
    leave_start: str = "18:00"
    leave_end: str = "20:00"
    workdays: list = field(default_factory=lambda: [0, 1, 2, 3, 4])
    remind_every_min: int = 2
    morning_reminders: bool = True
    morning_beep: bool = True
    lid_alarm: bool = True
    session_alarm: bool = True
    left_wifi_notice: bool = True
    alert_volume: int = 100
    ring_seconds: int = 20

    def validate(self):
        """Return a list of human-readable problems (empty when valid)."""
        errors = []
        try:
            check_url(self.url)
        except ValueError as e:
            errors.append(str(e))
        if not _DB_NAME.fullmatch(self.database):
            errors.append("Database name may only contain letters, digits, '.', '_' and '-'")
        if not self.ssid.strip():
            errors.append("Office Wi-Fi name is required")
        for start, end, label in ((self.arrive_start, self.arrive_end, "Arrival"),
                                  (self.leave_start, self.leave_end, "Departure")):
            try:
                if parse_hm(start) >= parse_hm(end):
                    errors.append(f"{label} window must end after it starts")
            except ValueError:
                errors.append(f"{label} window: use HH:MM (24 h)")
        if not set(self.workdays) <= set(range(7)):
            errors.append("Invalid workdays")
        if not 1 <= self.remind_every_min <= 60:
            errors.append("Reminder interval must be 1-60 minutes")
        if not 10 <= self.alert_volume <= 100:
            errors.append("Alert volume must be 10-100 %")
        if not 3 <= self.ring_seconds <= MAX_RING_SECONDS:
            errors.append(f"Ring duration must be 3-{MAX_RING_SECONDS} s")
        return errors

    @classmethod
    def load(cls):
        """Saved settings, or defaults when the file is missing or invalid (never raises)."""
        try:
            data = json.loads(CONFIG_FILE.read_text())
            cfg = cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError, TypeError) as e:
            _log.warning("Ignoring unreadable %s: %s", CONFIG_FILE, e)
            return cls()
        if errors := cfg.validate():
            _log.warning("Ignoring invalid %s: %s", CONFIG_FILE, "; ".join(errors))
            return cls()
        return cfg

    def save(self):
        """Atomic write, readable by the user only. Raises OSError."""
        CONFIG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = CONFIG_FILE.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(asdict(self), f, indent=2)
        os.replace(tmp, CONFIG_FILE)


# ---------------------------------------------------------------- API key (GNOME Keyring)

_SCHEMA = Secret.Schema.new("com.odoo.AttendanceGuard", Secret.SchemaFlags.NONE,
                            {"account": Secret.SchemaAttributeType.STRING})
_ATTRS = {"account": "api-key"}


def load_key():
    """Return (key, locked), without prompting. Raises GLib.Error if the keyring is unavailable.

    key is "" when no key is stored, or when it is stored in a locked keyring: locked is then True.
    Automatic login leaves the login keyring locked until the user types their password.
    """
    service = Secret.Service.get_sync(Secret.ServiceFlags.NONE, None)
    items = service.search_sync(_SCHEMA, _ATTRS, Secret.SearchFlags.LOAD_SECRETS, None)
    for item in items:
        secret = None if item.get_locked() else item.get_secret()
        if secret:
            return secret.get_text(), False
    return "", bool(items)


def save_key(key):
    Secret.password_store_sync(_SCHEMA, _ATTRS, Secret.COLLECTION_DEFAULT,
                               "Odoo Attendance Guard API key", key, None)


def delete_key():
    Secret.password_clear_sync(_SCHEMA, _ATTRS, None)


def forget_everything():
    """Remove settings, cache and the stored API key (used by --uninstall)."""
    try:
        delete_key()
    except GLib.Error as e:
        _log.warning("Could not remove the API key from the keyring: %s", e.message)
    for path in (CONFIG_DIR, CACHE_DIR):
        shutil.rmtree(path, ignore_errors=True)
