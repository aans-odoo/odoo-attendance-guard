<div align="center">

<img src="attendance_guard/icons/com.odoo.AttendanceGuard.svg" width="88" alt="Attendance Guard icon">

# Attendance Guard

**Never forget to check in or out of Odoo again.**

A small Ubuntu app that shows your Odoo attendance as a dot in the top bar,<br>
reminds you to check in when you arrive, and rings if you leave the office still checked in.

![Attendance Guard dashboard](docs/overview.png)

</div>

---

## Why you'll want it

Checking in and out is mandatory, works only on the office Wi-Fi, and is easy to forget. A miss means fixing your attendance later, and checking the dashboard all day to be sure gets old fast.

**Attendance Guard keeps track for you, so you can stop thinking about it.**

| | |
|---|---|
| **Know at a glance** | A dot in the top bar: **green** when you're checked in, **red** when you're not. One click shows *"Checked in since 09:12 · 7h 48m today"*. |
| **Never miss a check-in** | Arrive on the office Wi-Fi without checking in, and it reminds you every 2 minutes until you do. |
| **Never leave checked in** | In the evening, closing the lid, suspending, logging out or shutting down while still checked in sets off an alarm. The laptop waits so you can check out. |
| **Hard to miss** | The alarm rings even when you're muted, then puts your volume back. |
| **Silent otherwise** | It acts only on your workdays, in your time windows, on the office Wi-Fi. |
| **Safe by design** | Read-only: it never checks you in or out. Your API key stays in GNOME Keyring. |
| **Updates in one click** | When a new version is out, click **Update now** in the app. |

**Ready in a couple of minutes:** one command and one API key. [Install it ↓](#install)

![The status dot in the top bar, with its menu open](docs/topbar.png)

---

## Install

You need Ubuntu 22.04 or newer with the standard GNOME desktop, and an Odoo 19+ account. It's tested on Ubuntu 24.04 with GNOME 46.

Paste this into a terminal:

```bash
wget -qO- https://raw.githubusercontent.com/aans-odoo/odoo-attendance-guard/main/install.sh | bash
```

That's all: there's nothing to clone. The installer:

1. installs any missing system packages (it asks for your password only if something is missing),
2. copies the app to `~/.local/share/attendance-guard`,
3. adds **Attendance Guard** to your apps and starts it at every login,
4. starts it now.

<sub>Prefer to read the script first? [It's here](install.sh), short and commented. From a clone, `./install.sh` does the same thing.</sub>

## Connect it to Odoo

The window opens by itself on first launch.

1. **Create a key in Odoo:** avatar → **My Profile** → **Account Security** → **New API Key**. Pick the longest duration offered and copy the key.
2. **Paste it** into Attendance Guard → **Connection** → *API key*.
3. Click **Test connection**. You should see `✓ Connected as <your name>`.

All settings save as you type. The defaults suit most of us; change them under **Schedule** if your hours differ.

| Setting | Default |
|---|---|
| Office Wi-Fi | `Odoo` |
| Workdays | Monday to Friday |
| Check-in reminders | 09:00–11:00, every 2 minutes |
| Departure alarm | 18:00–20:00 |
| Alarm | 100 % volume, 20 seconds |

<p align="center">
  <img src="docs/schedule.png" width="49%" alt="Schedule settings">
  <img src="docs/alerts.png" width="49%" alt="Alert settings">
</p>

---

## What happens when

| Situation | What Attendance Guard does |
|---|---|
| You arrive on the office Wi-Fi during the arrival window, **not checked in** | A notification, plus a 2 s beep if enabled, every few minutes until you check in. |
| Departure window, office Wi-Fi, **still checked in** | The departure guard is **armed**. |
| … and you **close the lid** | The laptop stays awake and rings for 20 s. Open the lid or check out to stop it; otherwise it suspends. With an external monitor connected it rings the same but doesn't suspend; unplug the monitor with the lid still closed and it rings again, then suspends. |
| … and you **log out, shut down or restart** | It rings as soon as GNOME's dialog opens. The dialog shows *"You are still checked in on Odoo"* and won't confirm by itself. |
| … and you **suspend from the menu or run `poweroff`** | It rings for the alarm duration (20 s by default) before the system goes down. This only warns you; it can't stop it. |
| You **leave the office Wi-Fi** while still checked in | One notification. |
| Odoo **can't be reached** during the departure window | You're treated as checked in, because one needless ring is better than a missed check-out. |

> **Working from home or on leave?** Choose **Pause alerts for today** in the top-bar menu. Alerts come back by themselves tomorrow.

---

## Privacy and security

- **The key stays in GNOME Keyring**, encrypted with your login password. It's never written to a file.
- **Requests go only to your Odoo server, over HTTPS.** Redirects are refused, so the key can't be forwarded anywhere else.
- **It's read-only.** It reads only your own attendance records and your name, and it never checks you in or out for you.
- **Updates come only from this GitHub repository, over HTTPS**, and install only when you click **Update now**. The app checks for a new version a few times a day by reading one small file; it sends nothing about you.
- **Settings are stored in** `~/.config/odoo-attendance-guard/config.json`, readable only by you. No telemetry, no third parties.
- **An API key has the same rights as your account.** If your laptop is lost, delete the key in Odoo (My Profile → Account Security).

## Update or uninstall

**Update:** when a new version is out, you get a notification, the top-bar dot blinks and keeps a blue badge, the top-bar menu starts with **Update available: version …**, and a banner **Update available** appears at the top of the window. Click **Update now** (in the notification or the window): the app downloads the new version, restarts by itself, and keeps your settings, key and start-at-login choice. If the new version needs an extra system package, Ubuntu asks for your password first.

To look right away, open **Alerts → System → Check for updates**. The same row shows the version you're running.

> Installed before version 1.1.0? Your copy can't update itself yet. Run the install command once more and you'll get the button from then on.

You can still update from a terminal at any time, by running the install command again:

```bash
wget -qO- https://raw.githubusercontent.com/aans-odoo/odoo-attendance-guard/main/install.sh | bash
```

**Uninstall:** this removes the app, launcher, autostart, settings and the stored key.

```bash
wget -qO- https://raw.githubusercontent.com/aans-odoo/odoo-attendance-guard/main/install.sh | bash -s -- --uninstall
```

## Troubleshooting

<details>
<summary><b>There's no dot in the top bar</b></summary>

The dot needs the AppIndicator extension, which Ubuntu enables by default. Turn it back on with:

```bash
gnome-extensions enable ubuntu-appindicators@ubuntu.com
```

Then log out and back in.
</details>

<details>
<summary><b>The dot is grey ("Unknown")</b></summary>

Open the menu: the first line shows the reason. Usually the key has expired or was revoked (*"API key rejected"*), or you're offline. Create a new key and paste it in **Connection**.
</details>

<details>
<summary><b>It asks for the API key again after a restart</b></summary>

The key is still saved. With automatic login, Ubuntu leaves GNOME Keyring locked until you type your password, so the app can't read it yet. The app now waits: **Connection** says the keyring is locked, and the key loads by itself within a minute of you typing your password, for example on the lock screen. To have it unlocked right at login, turn off automatic login in **Settings → System → Users**.
</details>

<details>
<summary><b>I didn't hear the alarm</b></summary>

Click **Alerts → Test alarm**. The alarm plays on your current output, so with headphones plugged in it plays in the headphones.
</details>

<details>
<summary><b>The update failed</b></summary>

The banner shows the reason, for example no internet connection. Click **Try again**. The installer's full output is in `~/.cache/odoo-attendance-guard/update.log`. If it keeps failing, update from a terminal with the install command, which shows each step.
</details>

<details>
<summary><b>I want to see the logs</b></summary>

Quit it from the menu, then run it in a terminal:

```bash
~/.local/share/attendance-guard/attendance-guard --debug
```
</details>

---

## For developers

Plain Python 3 and GTK 3 (PyGObject), using only system packages: no pip and no virtualenv.

```
attendance-guard        launcher script (--background, --debug, --install, --uninstall)
attendance_guard/
├── guard.py            the app: polls Odoo, applies the rules, rings, top-bar menu
├── window.py           dashboard and autosaving settings
├── rules.py            when to remind and when to arm (pure functions)
├── odoo_client.py      read-only JSON-2 client (/json/2/hr.attendance/search_read)
├── config.py           settings file and GNOME Keyring
├── system.py           Wi-Fi, volume, and logind / UPower / GNOME session over D-Bus
├── alerts.py           alarm loop and notifications
├── desktop.py          launcher and autostart entries
├── updates.py          update check and one-click update
└── theme.py · style.css · icons/
tests/
```

Run from the source folder and run the tests:

```bash
./attendance-guard --debug
python3 -m unittest discover -s tests -t .
```

**How it works:**
- It finds your user from the API key (`res.users.context_get`), then reads your `hr.attendance` records. An attendance without `check_out` means you're checked in.
- It reads them every minute only on the office Wi-Fi during the arrival window (until you check in) and the departure window. Otherwise once an hour, or every 5 minutes while the status is unknown, plus right away when you open the window, join or leave the office Wi-Fi, wake the laptop, or close the lid. That's at most about 260 requests on an office day (usually far fewer) and about 24 on other days, instead of 1440.
- Before it rings for a closed lid or warns that you left the office checked in, it reads your attendance again, so a checkout made a moment ago never rings.
- While armed, it holds logind inhibitor locks: a *block* on the lid switch, and a *delay* on sleep and shutdown.
- It registers a GNOME session inhibitor, so the logout dialog explains why.
- It watches the session bus to ring as soon as that dialog opens.

**Releasing an update:** bump `__version__` in `attendance_guard/__init__.py` and push to `main`. Installed copies read that file from `raw.githubusercontent.com` 30 s after start and every 6 hours, and offer the update when the version is higher. A push without a version bump isn't offered. **Update now** runs the latest `install.sh` the same way as the install command, so a new system package added to `DEPS` is installed too (through the graphical password prompt). A copy run from a source folder doesn't check for updates: use `git pull`.
