"""Read your own attendance from Odoo through the JSON-2 API (Odoo 19+), authenticated by an API key."""
import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import __version__
from .config import check_url

_log = logging.getLogger(__name__)
_ODOO_DATETIME = "%Y-%m-%d %H:%M:%S"  # UTC


class OdooError(Exception):
    """A failure worth showing to the user as is."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # urllib would forward the Authorization header to the new location: never do that.
        raise OdooError(f"Server redirects to {newurl}. Use that address as the URL.")


_opener = urllib.request.build_opener(_NoRedirect)


def call(cfg, key, model, method, payload, timeout=10):
    """POST /json/2/<model>/<method> and return the decoded JSON. Raises OdooError."""
    headers = {
        "Authorization": f"bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": f"odoo-attendance-guard/{__version__}",
    }
    if cfg.database:
        headers["X-Odoo-Database"] = cfg.database
    req = urllib.request.Request(f"{check_url(cfg.url)}/json/2/{model}/{method}",
                                 json.dumps(payload).encode(), headers, method="POST")
    try:
        with _opener.open(req, timeout=timeout) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise OdooError("API key rejected. Create a new one in Odoo: My Profile > Security.") from None
        try:
            msg = json.load(e).get("message") or e.reason
        except ValueError:
            msg = e.reason
        raise OdooError(f"HTTP {e.code}: {str(msg)[:200]}") from None
    except urllib.error.URLError as e:
        raise OdooError(f"Cannot reach server: {e.reason}") from None
    except (TimeoutError, OSError, ValueError) as e:
        raise OdooError(str(e) or type(e).__name__) from None


def whoami(cfg, key, timeout=10):
    """Return (uid, name) of the API key's owner."""
    uid = call(cfg, key, "res.users", "context_get", {}, timeout)["uid"]
    name = call(cfg, key, "res.users", "read", {"ids": [uid], "fields": ["name"]}, timeout)[0]["name"]
    return uid, name


@dataclass
class Status:
    checked_in: bool | None = None                # None: unknown (no key, offline, error)
    since: datetime | None = None                 # local time of the open check-in
    worked: timedelta = timedelta()               # worked today
    segments: list = field(default_factory=list)  # [(start, end)] local, clipped to today
    error: str = ""

    def advance(self, now):
        """Extend the open check-in to now, so worked time stays current between polls."""
        if self.checked_in and self.segments and now > self.segments[-1][1]:
            start, end = self.segments[-1]
            self.segments[-1] = (start, now)
            self.worked += now - end


def _parse_dt(value):
    return datetime.strptime(value, _ODOO_DATETIME).replace(tzinfo=timezone.utc).astimezone()


def build_status(rows, now):
    """rows: hr.attendance search_read, newest first (today's + any open one)."""
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    status = Status(checked_in=bool(rows) and not rows[0]["check_out"])
    if status.checked_in:
        status.since = _parse_dt(rows[0]["check_in"])
    for row in reversed(rows):
        start = max(_parse_dt(row["check_in"]), midnight)
        end = _parse_dt(row["check_out"]) if row["check_out"] else now
        if end > start:
            status.worked += end - start
            status.segments.append((start, end))
    return status


def fetch_status(cfg, key, uid, now=None, timeout=10):
    now = now or datetime.now().astimezone()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    domain = [
        ["employee_id.user_id", "=", uid],
        "|", ["check_in", ">=", midnight.astimezone(timezone.utc).strftime(_ODOO_DATETIME)],
        ["check_out", "=", False],
    ]
    rows = call(cfg, key, "hr.attendance", "search_read",
                {"domain": domain, "fields": ["check_in", "check_out"], "order": "check_in desc", "limit": 50},
                timeout)
    return build_status(rows, now)


def check(cfg, key, user=None):
    """Return (user, status) where user is (uid, name) or None. Never raises: failures go to status.error."""
    try:
        user = user or whoami(cfg, key)
        return user, fetch_status(cfg, key, user[0])
    except OdooError as e:
        return user, Status(error=str(e))
    except Exception:  # noqa: BLE001 - a malformed answer must not kill the background poller
        _log.exception("Unexpected answer from Odoo")
        return user, Status(error="Unexpected answer from Odoo")
