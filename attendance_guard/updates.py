"""Update check against the GitHub repository, and the one-click update (runs the latest installer).

A release is a bump of __version__ on the main branch: the app compares it with its own version.
raw.githubusercontent.com is used instead of the GitHub API, whose 60 requests/hour limit is shared
by everyone behind the same office IP.
"""
import logging
import os
import re
import signal
import subprocess
import urllib.error
import urllib.request

from . import __version__
from .config import CACHE_DIR, DATA_HOME
from .desktop import SCRIPT

_log = logging.getLogger(__name__)

REPO = "aans-odoo/odoo-attendance-guard"
BRANCH = "main"
RAW_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"
INSTALL_DIR = DATA_HOME / "attendance-guard"   # must match DEST in install.sh
LOG_FILE = CACHE_DIR / "update.log"
INSTALL_TIMEOUT_SECONDS = 15 * 60              # apt-get and the password prompt can be slow
_MAX_DOWNLOAD = 256 * 1024
_VERSION = re.compile(r'^__version__\s*=\s*["\'](\d+(?:\.\d+)*)["\']', re.MULTILINE)
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


class UpdateError(Exception):
    """A failure worth showing to the user as is."""


def parse_version(text):
    """'1.2.0' -> (1, 2, 0). Raises ValueError."""
    if not re.fullmatch(r"\d+(\.\d+)*", text):
        raise ValueError(f"Not a version: {text!r}")
    return tuple(int(part) for part in text.split("."))


def is_newer(remote, local=__version__):
    """True if version string remote is above local. 1.2 and 1.2.0 are equal."""
    a, b = parse_version(remote), parse_version(local)
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def version_in(source):
    """The __version__ declared in a Python source text. Raises UpdateError."""
    match = _VERSION.search(source)
    if not match:
        raise UpdateError("No version found in the repository")
    return match.group(1)


def installed():
    """True when running the copy made by install.sh. A source checkout updates with git instead."""
    return SCRIPT.parent == INSTALL_DIR


def _download(path, timeout=15):
    req = urllib.request.Request(f"{RAW_URL}/{path}", headers={"User-Agent": f"odoo-attendance-guard/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(_MAX_DOWNLOAD + 1)
    except urllib.error.HTTPError as e:
        raise UpdateError(f"GitHub answered HTTP {e.code}") from None
    except urllib.error.URLError as e:
        raise UpdateError(f"Cannot reach GitHub: {e.reason}") from None
    except (TimeoutError, OSError) as e:
        raise UpdateError(f"Cannot reach GitHub: {e or type(e).__name__}") from None
    if len(data) > _MAX_DOWNLOAD:
        raise UpdateError(f"Unexpectedly large file: {path}")
    try:
        return data.decode()
    except UnicodeDecodeError:
        raise UpdateError(f"Unexpected content in {path}") from None


def latest_version():
    """Version on the main branch. Raises UpdateError."""
    return version_in(_download("attendance_guard/__init__.py"))


def _last_line(text):
    lines = [_ANSI.sub("", line).strip(" ✗›") for line in text.splitlines() if line.strip()]
    return lines[-1][:200] if lines else ""


def run_installer():
    """Download and run the latest install.sh, as the README's install command does. Blocks.

    On success the installer stops this process and starts the new version, so this rarely returns.
    Returns normally if the installer exited cleanly. Raises UpdateError with the reason otherwise;
    the full output is in LOG_FILE.
    """
    script = _download("install.sh")
    if not script.startswith("#!/usr/bin/env bash"):
        raise UpdateError("Unexpected content in install.sh")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "w+") as log:
        # A new session so the installer survives stopping this app; cwd "/" so it downloads
        # the app instead of using a local folder, exactly like `wget ... | bash`.
        proc = subprocess.Popen(["bash", "-s"], stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                                cwd="/", start_new_session=True, text=True)
        try:
            proc.communicate(script, timeout=INSTALL_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            raise UpdateError("The installer took too long and was stopped") from None
        if proc.returncode:
            log.seek(0)
            reason = _last_line(log.read()) or f"installer exited with code {proc.returncode}"
            _log.error("Update failed (log: %s): %s", LOG_FILE, reason)
            raise UpdateError(reason)
