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

Checking in and out is mandatory, it only works on the office Wi-Fi, and it's easy to forget. Then you end up opening the dashboard three times a day just to see whether you did.

Attendance Guard remembers for you:

| | |
|---|---|
| 🟢 **See your status at a glance** | A dot in the top-right corner: **green** when you're checked in, **red** when you're not. Open it for *"Checked in since 09:12 · 7h 48m today"*. |
| ☀️ **Reminders when you arrive** | On the office Wi-Fi in the morning and not checked in? A notification and a short beep every 2 minutes until you check in. |
| 🌙 **An alarm before you leave** | In the evening, if you're still checked in, closing the lid, suspending, logging out or shutting down sets off an alarm. The laptop waits so you can check out. |
| 🔊 **Rings even when muted** | The alarm unmutes and turns the volume up, then puts your volume and mute setting back. |
| 🧘 **Quiet the rest of the time** | It only acts on your workdays, during your time windows, on the office Wi-Fi. Everything else is left alone. |
| ⬆️ **One-click updates** | When a new version is out, the window shows **Update available** and the top-bar menu says so too. Click **Update now** and it restarts on the new version. |
| 🔐 **Secure** | Your API key is stored in GNOME Keyring and the app only *reads* your own attendance. It never checks you in or out. |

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
| … and you **close the lid** | The laptop stays awake and rings for 20 s. Open the lid or check out to stop it; otherwise it suspends. Nothing happens if an external monitor is connected. |
| … and you **log out, shut down or restart** | It rings as soon as GNOME's dialog opens. The dialog shows *"You are still checked in on Odoo"* and won't confirm by itself. |
| … and you **suspend from the menu or run `poweroff`** | It rings for the alarm duration (20 s by default) before the system goes down. This only warns you; it can't stop it. |
| You **leave the office Wi-Fi** while still checked in | One notification. |
| Odoo **can't be reached** during the departure window | You're treated as checked in, because one needless ring is better than a missed check-out. |

> 💡 **Working from home or on leave?** Choose **Pause alerts for today** in the top-bar menu. Alerts come back by themselves tomorrow.

---

## Privacy and security

- 🔑 **The key stays in GNOME Keyring**, encrypted with your login password. It's never written to a file.
- 🌐 **Requests go only to your Odoo server, over HTTPS.** Redirects are refused, so the key can't be forwarded anywhere else.
- 👀 **It's read-only.** It reads only your own attendance records and your name, and it never checks you in or out for you.
- ⬆️ **Updates come only from this GitHub repository, over HTTPS**, and install only when you click **Update now**. The app checks for a new version a few times a day by reading one small file; it sends nothing about you.
- 📁 **Settings are stored in** `~/.config/odoo-attendance-guard/config.json`, readable only by you. No telemetry, no third parties.
- ⚠️ An API key has the same rights as your account. If your laptop is lost, delete the key in Odoo (My Profile → Account Security).

## Update or uninstall

**Update:** when a new version is out, a banner **Update available** appears at the top of the window, and the top-bar menu shows **Update available: version …**. Click **Update now**: the app downloads the new version, restarts by itself, and keeps your settings, key and start-at-login choice. If the new version needs an extra system package, Ubuntu asks for your password first.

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
- It finds your user from the API key (`res.users.context_get`), then reads your `hr.attendance` records every minute. An attendance without `check_out` means you're checked in.
- While armed, it holds logind inhibitor locks: a *block* on the lid switch, and a *delay* on sleep and shutdown.
- It registers a GNOME session inhibitor, so the logout dialog explains why.
- It watches the session bus to ring as soon as that dialog opens.

**Releasing an update:** bump `__version__` in `attendance_guard/__init__.py` and push to `main`. Installed copies read that file from `raw.githubusercontent.com` 30 s after start and every 6 hours, and offer the update when the version is higher. A push without a version bump isn't offered. **Update now** runs the latest `install.sh` the same way as the install command, so a new system package added to `DEPS` is installed too (through the graphical password prompt). A copy run from a source folder doesn't check for updates: use `git pull`.
