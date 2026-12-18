"""The main window: an overview dashboard plus autosaving Connection / Schedule / Alerts settings."""
import math
import subprocess
import threading
from datetime import datetime

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from . import APP_NAME, __version__, config, desktop, odoo_client, system, updates  # noqa: E402
from .theme import APP_ICON, COLORS, ICON_NAMES, STATE_TEXT, WARN_COLOR, rgb  # noqa: E402

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
TYPING_DELAY_MS = 1500   # text fields: save once you pause typing
CLICK_DELAY_MS = 600     # switches, day buttons, spin buttons, slider
MIN_SAVING_MS = 700      # keep "Saving…" readable instead of a flash
FADE_AFTER_MS = 1800     # "Saved" toast lifetime
TEST_HINT = "Checks the key and reads your current attendance."
TIMELINE_HOURS = (6, 22)
EVENT_COLORS = {"alert": COLORS[False], "warn": WARN_COLOR, "ok": COLORS[True], "info": COLORS[None]}


# ---------------------------------------------------------------- widget helpers

def label(text="", *classes, xalign=0.0, **kw):
    lbl = Gtk.Label(label=text, xalign=xalign, **kw)
    for c in classes:
        lbl.get_style_context().add_class(c)
    return lbl


def card(title=None, *classes):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    for c in ("card",) + classes:
        box.get_style_context().add_class(c)
    if title:
        box.pack_start(label(title, "card-title"), False, False, 0)
    return box


def row(title, subtitle, widget):
    """A settings row: title and description (text or a label widget) on the left, control on the right."""
    box = Gtk.Box(spacing=18)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
    text.pack_start(label(title, "row-title"), False, False, 0)
    if isinstance(subtitle, Gtk.Widget):
        text.pack_start(subtitle, False, False, 0)
    elif subtitle:
        text.pack_start(label(subtitle, "muted", wrap=True, max_width_chars=60), False, False, 0)
    box.pack_start(text, True, True, 0)
    widget.set_valign(Gtk.Align.CENTER)
    box.pack_end(widget, False, False, 0)
    return box


def button(text, callback, *classes):
    btn = Gtk.Button(label=text)
    for c in ("btn",) + classes:
        btn.get_style_context().add_class(c)
    btn.connect("clicked", callback)
    return btn


def entry(width=28, **kw):
    return Gtk.Entry(width_chars=width, **kw)


def set_kind(widget, kind):
    """Switch the widget's state class among saving / ok / err (or none)."""
    ctx = widget.get_style_context()
    for c in ("saving", "ok", "err"):
        ctx.remove_class(c)
    if kind:
        ctx.add_class(kind)


def rounded(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


# ---------------------------------------------------------------- window

class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME)
        self.app = app
        self.get_style_context().add_class("aag")
        self.set_default_size(1080, 740)
        self.set_icon_from_file(str(APP_ICON))
        self.connect("delete-event", self._on_close)
        self._loading = False
        self._save_timer = self._fade_timer = self._done_timer = None

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=150)
        self.set_titlebar(self._header())
        self.stack.add_titled(self._overview_page(), "overview", "Overview")
        self.stack.add_titled(self._settings_page(self._connection_cards()), "connection", "Connection")
        self.stack.add_titled(self._settings_page(self._schedule_cards()), "schedule", "Schedule")
        self.stack.add_titled(self._settings_page(self._alert_cards()), "alerts", "Alerts")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.pack_start(self._update_banner(), False, False, 0)
        content.pack_start(self.stack, True, True, 0)
        overlay = Gtk.Overlay()
        overlay.add(content)
        overlay.add_overlay(self._toast())
        self.add(overlay)

        self._load_form(app.cfg)
        self._watch_form()
        self.render()
        GLib.timeout_add_seconds(30, lambda: self.timeline.queue_draw() or True)

    def _on_close(self, *_):
        self.flush_save()
        self.hide()
        return True  # keep running in the top bar

    # ------------------------------------------------------------ header and toast

    def _header(self):
        header = Gtk.HeaderBar(show_close_button=True)
        brand = Gtk.Box(spacing=10)
        logo = Gtk.DrawingArea()
        logo.set_size_request(26, 26)
        logo.connect("draw", self._draw_logo)
        brand.pack_start(logo, False, False, 0)
        brand.pack_start(label(APP_NAME, "brand"), False, False, 0)
        header.pack_start(brand)

        tabs = Gtk.StackSwitcher(stack=self.stack)
        header.set_custom_title(tabs)

        self.pill = label("", use_markup=True)
        self.refresh_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120)
        self.refresh_stack.add_named(Gtk.Image.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON), "icon")
        spinner = Gtk.Spinner(active=True, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        spinner.set_size_request(18, 18)  # visually matches the 16 px refresh glyph
        self.refresh_stack.add_named(spinner, "spin")
        self.refresh_btn = Gtk.Button(tooltip_text="Refresh now", valign=Gtk.Align.CENTER)
        self.refresh_btn.get_style_context().add_class("icon-btn")
        self.refresh_btn.add(self.refresh_stack)
        self.refresh_btn.connect("clicked", self._on_refresh)
        pill_box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        pill_box.get_style_context().add_class("pill")
        pill_box.pack_start(self.pill, False, False, 0)
        pill_box.pack_start(self.refresh_btn, False, False, 0)
        header.pack_end(pill_box)

        self._header_sizes = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)  # status pill as tall as the tabs
        self._header_sizes.add_widget(tabs)
        self._header_sizes.add_widget(pill_box)
        return header

    def _toast(self):
        self.toast_spinner = Gtk.Spinner(active=True)
        self.toast_label = label("", wrap=True, max_width_chars=70)
        self.toast_box = Gtk.Box(spacing=10, margin=18)  # margin leaves room for the shadow
        self.toast_box.get_style_context().add_class("toast")
        self.toast_box.pack_start(self.toast_spinner, False, False, 0)
        self.toast_box.pack_start(self.toast_label, False, False, 0)
        self.toast = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_UP, transition_duration=220,
                                  halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=10)
        self.toast.add(self.toast_box)
        return self.toast

    def flash(self, text, kind):
        """Show the toast. kind: saving (spinner) | ok (hides itself) | err (stays until the next edit)."""
        if self._fade_timer:
            GLib.source_remove(self._fade_timer)
            self._fade_timer = None
        self.toast_label.set_text(text)
        set_kind(self.toast_box, kind)
        self.toast_spinner.set_visible(kind == "saving")
        self.toast.set_reveal_child(True)
        if kind == "ok":
            self._fade_timer = GLib.timeout_add(FADE_AFTER_MS, self._hide_toast)

    def _hide_toast(self):
        self._fade_timer = None
        self.toast.set_reveal_child(False)
        return False

    def _update_banner(self):
        """Shown above every tab while a newer version is available (or its update failed)."""
        self.update_title = label("", "row-title")
        self.update_sub = label("", "muted", wrap=True, max_width_chars=90)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, valign=Gtk.Align.CENTER)
        text.pack_start(self.update_title, False, False, 0)
        text.pack_start(self.update_sub, False, False, 0)
        self.update_spinner = Gtk.Spinner(active=True, no_show_all=True, valign=Gtk.Align.CENTER)
        self.update_spinner.get_accessible().set_name("Updating")
        self.update_btn = button("Update now", lambda *_: self.app.install_update(), "primary")
        self.update_btn.set_valign(Gtk.Align.CENTER)
        bar = self.update_bar = Gtk.Box(spacing=14, margin_start=20, margin_end=20, margin_top=16)
        for c in ("card", "update"):
            bar.get_style_context().add_class(c)
        icon = Gtk.Image.new_from_icon_name("software-update-available-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        bar.pack_start(icon, False, False, 0)
        bar.pack_start(text, True, True, 0)
        bar.pack_end(self.update_btn, False, False, 0)
        bar.pack_end(self.update_spinner, False, False, 0)
        self.update_banner = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                          transition_duration=200)
        self.update_banner.add(bar)
        return self.update_banner

    def render_update(self):
        app = self.app
        updating = app.update_busy and bool(app.update_version)
        if app.update_error:
            title, sub = "Update failed", f"{app.update_error}. Full log: {updates.LOG_FILE}"
        elif updating:
            title, sub = f"Updating to version {app.update_version}…", \
                "Attendance Guard will restart by itself in a moment."
        else:
            title, sub = (f"Update available: version {app.update_version}",
                          f"You have version {__version__}. Attendance Guard restarts after the update; "
                          "your settings and API key are kept.")
        self.update_title.set_text(title)
        self.update_sub.set_text(sub)
        set_kind(self.update_sub, "err" if app.update_error else None)
        set_kind(self.update_bar, "err" if app.update_error else None)
        self.update_btn.set_label("Try again" if app.update_error else "Update now")
        self.update_btn.set_sensitive(not app.update_busy)
        self.update_spinner.set_visible(updating)
        self.update_banner.set_reveal_child(bool(app.update_version))

        if updates.installed():
            note = app.update_note or "Not checked yet"
        else:
            note = "Running from a source folder: update it with git pull"
        self.version_label.set_text(f"{__version__} · {note}")
        self.check_btn.set_sensitive(updates.installed() and not app.update_busy)

    def _on_refresh(self, _btn):
        self.app.refresh()
        self._show_busy(True)

    def _show_busy(self, busy):
        self.refresh_stack.set_visible_child_name("spin" if busy else "icon")
        self.refresh_btn.set_sensitive(not busy)

    # ------------------------------------------------------------ overview

    def _overview_page(self):
        grid = Gtk.Grid(column_spacing=16, row_spacing=16, margin=20, column_homogeneous=True)

        hero = card("Attendance", "glass")
        state_row = Gtk.Box(spacing=10)
        self.dot = Gtk.DrawingArea(valign=Gtk.Align.CENTER)
        self.dot.set_size_request(18, 18)
        self.dot.connect("draw", self._draw_dot)
        self.state_label = label("", "state")
        state_row.pack_start(self.dot, False, False, 0)
        state_row.pack_start(self.state_label, False, False, 0)
        hero.pack_start(state_row, False, False, 0)
        nums = Gtk.Box()
        self.num_main = label("0", "hero-num")
        self.num_dim = label("h 00m", "hero-dim")
        nums.pack_start(self.num_main, False, False, 0)
        nums.pack_start(self.num_dim, False, False, 0)
        nums.pack_start(label("worked today", "muted", valign=Gtk.Align.END, margin_bottom=14, margin_start=10),
                        False, False, 0)
        hero.pack_start(nums, False, False, 0)
        self.hero_sub = label("", "muted", wrap=True)
        hero.pack_end(self.hero_sub, False, False, 0)
        grid.attach(hero, 0, 0, 2, 1)

        wifi = card("Office Wi-Fi")
        self.wifi_name = label("", "big")
        self.wifi_state = label("", "muted")
        wifi.pack_start(self.wifi_name, False, False, 0)
        wifi.pack_end(self.wifi_state, False, False, 0)
        grid.attach(wifi, 2, 0, 1, 1)

        self.guard_card = card("Departure guard")
        self.guard_state = label("", "big")
        self.guard_sub = label("", "muted", wrap=True)
        self.guard_card.pack_start(self.guard_state, False, False, 0)
        self.guard_card.pack_end(self.guard_sub, False, False, 0)
        grid.attach(self.guard_card, 3, 0, 1, 1)

        today = card("Today")
        self.timeline = Gtk.DrawingArea()
        self.timeline.set_size_request(-1, 120)
        self.timeline.connect("draw", self._draw_timeline)
        today.pack_start(self.timeline, True, True, 0)
        grid.attach(today, 0, 1, 4, 1)

        plan = card("Plan")
        self.plan_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        plan.pack_start(self.plan_box, False, False, 0)
        grid.attach(plan, 0, 2, 2, 1)

        self.activity_card = card("Activity")
        self.events_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.activity_card.pack_start(self.events_box, False, False, 0)
        grid.attach(self.activity_card, 2, 2, 2, 1)
        return grid

    def render(self):
        """Redraw everything from the app state (called after each poll and on changes)."""
        app, st, cfg = self.app, self.app.status, self.app.cfg
        self._show_busy(app.busy)
        self.pill.set_markup(f'<span foreground="{COLORS[st.checked_in]}">●</span>  {STATE_TEXT[st.checked_in]}')

        self.state_label.set_text(STATE_TEXT[st.checked_in])
        ctx = self.state_label.get_style_context()
        for name in ICON_NAMES.values():
            ctx.remove_class(f"state-{name}")
        ctx.add_class(f"state-{ICON_NAMES[st.checked_in]}")
        hours, minutes = divmod(int(st.worked.total_seconds() // 60), 60)
        self.num_main.set_text(str(hours))
        self.num_dim.set_text(f"h {minutes:02d}m")
        bits = []
        if st.since:
            bits.append(f"In since {st.since:%a %H:%M}")
        if app.user:
            bits.append(app.user[1])
        if st.error:
            bits.append(st.error)
        elif app.synced:
            bits.append(f"Synced {app.synced:%H:%M}")
        self.hero_sub.set_text(" · ".join(bits))
        self.dot.queue_draw()

        self.wifi_name.set_text(cfg.ssid)
        self.wifi_state.set_markup(
            f'<span foreground="{COLORS[True] if app.on_wifi else COLORS[None]}">●</span> '
            f'{"Connected" if app.on_wifi else "Not connected"}')

        ctx = self.guard_card.get_style_context()
        ctx.remove_class("alert")
        if app.paused():
            state, sub = "Paused", "All alerts are off until tomorrow."
        elif app.armed():
            state, sub = "Armed", "Closing the lid, suspending, logging out or shutting down will ring."
            ctx.add_class("alert")
        else:
            state, sub = "Idle", f"Arms {cfg.leave_start}–{cfg.leave_end} on {cfg.ssid} Wi-Fi while you are checked in."
        self.guard_state.set_text(state)
        self.guard_sub.set_text(sub)

        for child in self.plan_box.get_children():
            child.destroy()
        for title, value in (
                ("Check-in reminders", f"{cfg.arrive_start}–{cfg.arrive_end}, every {cfg.remind_every_min} min"
                 if cfg.morning_reminders else "Off"),
                ("Departure alarm", f"{cfg.leave_start}–{cfg.leave_end}" if cfg.lid_alarm or cfg.session_alarm
                 else "Off"),
                ("Workdays", ", ".join(DAYS[d] for d in sorted(cfg.workdays)) or "None")):
            line = Gtk.Box(spacing=12)
            line.pack_start(label(title, "row-title"), True, True, 0)
            line.pack_end(label(value, "muted", xalign=1), False, False, 0)
            self.plan_box.pack_start(line, False, False, 0)
        self.plan_box.show_all()
        self.timeline.queue_draw()
        self.render_events()
        self.render_update()
        self._update_key_state()

    def render_events(self):
        for child in self.events_box.get_children():
            child.destroy()
        events = self.app.events or [(datetime.now(), "Watching your attendance", "info")]
        for when, text, level in events:
            line = Gtk.Box(spacing=10)
            line.pack_start(label(f'<span foreground="{EVENT_COLORS[level]}">●</span>', use_markup=True),
                            False, False, 0)
            line.pack_start(label(text, "row-title", ellipsize=Pango.EllipsizeMode.END), True, True, 0)
            line.pack_end(label(f"{when:%H:%M}", "muted"), False, False, 0)
            self.events_box.pack_start(line, False, False, 0)
        self.events_box.show_all()
        ctx = self.activity_card.get_style_context()
        if any(level == "alert" for _, _, level in self.app.events[:2]):
            ctx.add_class("alert")
        else:
            ctx.remove_class("alert")

    # ------------------------------------------------------------ drawing

    def _draw_logo(self, _area, cr):
        cr.set_source_rgb(*rgb("#e9e9eb"))
        cr.set_line_width(2.6)
        cr.set_line_cap(1)  # round
        for i in range(4):
            cr.move_to(3 + i * 5, 22)
            cr.line_to(10 + i * 5, 6)
        cr.stroke()

    def _draw_dot(self, area, cr):
        r, g, b = rgb(COLORS[self.app.status.checked_in])
        c = area.get_allocated_width() / 2
        cr.set_source_rgba(r, g, b, 0.25)
        cr.arc(c, c, c, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgb(r, g, b)
        cr.arc(c, c, c * 0.55, 0, 2 * math.pi)
        cr.fill()

    def _draw_timeline(self, area, cr):
        """06:00-22:00 track: reminder/alarm windows, today's attendances (green) and a 'now' marker."""
        first, last = TIMELINE_HOURS
        left, span, top, bar = 4, area.get_allocated_width() - 8, 30, 38

        def x(t):
            hours = min(max(t.hour + t.minute / 60, first), last)
            return left + span * (hours - first) / (last - first)

        cfg, st = self.app.cfg, self.app.status
        cr.select_font_face("Ubuntu")
        cr.set_font_size(11)
        for start, end, color, name in ((cfg.arrive_start, cfg.arrive_end, COLORS[True], "arrive"),
                                        (cfg.leave_start, cfg.leave_end, COLORS[False], "leave")):
            a, b = x(config.parse_hm(start)), x(config.parse_hm(end))
            cr.set_source_rgba(*rgb(color), 0.10)
            rounded(cr, a, top - 22, b - a, bar + 30, 10)
            cr.fill()
            cr.set_source_rgba(*rgb(color), 0.8)
            cr.move_to(a + 8, top - 8)
            cr.show_text(name)
        cr.set_source_rgba(1, 1, 1, 0.05)
        rounded(cr, left, top, span, bar, 12)
        cr.fill()
        steps = (last - first) * 4
        cr.set_source_rgba(1, 1, 1, 0.07)
        for i in range(1, steps):
            cr.rectangle(left + span * i / steps, top + 9, 1, bar - 18)
        cr.fill()
        r, g, b = rgb(COLORS[True])
        for start, end in st.segments:
            a, z = x(start), x(end)
            if z - a < 1:
                continue
            cr.set_source_rgba(r, g, b, 0.85)
            rounded(cr, a, top + 4, max(z - a, 6), bar - 8, 9)
            cr.fill()
        nx = x(datetime.now())
        cr.set_source_rgba(1, 1, 1, 0.9)
        cr.rectangle(nx - 1, top - 4, 2, bar + 8)
        cr.fill()
        cr.arc(nx, top - 6, 3.5, 0, 2 * math.pi)
        cr.fill()
        cr.set_source_rgba(1, 1, 1, 0.4)
        for hour in range(first, last + 1, 2):
            text = f"{hour:02d}:00"
            ext = cr.text_extents(text)
            tx = left + span * (hour - first) / (last - first) - ext.width / 2
            cr.move_to(min(max(tx, left), left + span - ext.width), top + bar + 22)
            cr.show_text(text)

    # ------------------------------------------------------------ settings pages

    def _settings_page(self, cards):
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=20, halign=Gtk.Align.CENTER)
        column.set_size_request(720, -1)
        for c in cards:
            column.pack_start(c, False, False, 0)
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.add(column)
        return scroller

    def _connection_cards(self):
        conn = card("Odoo connection")
        self.url_entry = entry(placeholder_text="https://www.odoo.com")
        self.db_entry = entry(placeholder_text="optional")
        self.key_entry = entry(visibility=False, placeholder_text="Paste a new API key",
                               input_purpose=Gtk.InputPurpose.PASSWORD)
        self.key_state = label("", "muted", wrap=True, max_width_chars=60)
        self.remove_btn = button("Remove", self._on_remove_key)
        key_box = Gtk.Box(spacing=8)
        key_box.pack_start(self.key_entry, False, False, 0)
        key_box.pack_start(self.remove_btn, False, False, 0)
        self.test_btn = button("Test connection", self._on_test)
        self.test_label = label(TEST_HINT, "muted", wrap=True, max_width_chars=60)
        sep = Gtk.Separator()
        sep.get_style_context().add_class("card-sep")
        conn.pack_start(row("Server URL", "Your Odoo address. HTTPS only.", self.url_entry), False, False, 0)
        conn.pack_start(row("Database", "Only needed if the server hosts several databases.", self.db_entry),
                        False, False, 0)
        conn.pack_start(row("API key", self.key_state, key_box), False, False, 0)
        conn.pack_start(sep, False, False, 0)
        conn.pack_start(row("Connection test", self.test_label, self.test_btn), False, False, 0)

        security = card("Security")
        security.pack_start(label(
            "Create the key in Odoo: avatar > My Profile > Account Security > New API Key. "
            "Choose the longest duration Odoo allows, and set a reminder to renew it.\n\n"
            "The key is stored encrypted in GNOME Keyring, never in a file. It is sent only over HTTPS, "
            "only to the server URL above, and redirects are refused. "
            "The key has the same rights as your account: if this laptop is lost, delete the key in Odoo.",
            "muted", wrap=True, max_width_chars=90), False, False, 0)
        return [conn, security]

    def _schedule_cards(self):
        office = card("Office")
        self.ssid_entry = entry(width=18)
        ssid_box = Gtk.Box(spacing=8)
        ssid_box.pack_start(self.ssid_entry, False, False, 0)
        ssid_box.pack_start(button("Use current", self._on_use_current_wifi), False, False, 0)
        office.pack_start(row("Office Wi-Fi name", "Alerts only fire while connected to this network.", ssid_box),
                          False, False, 0)
        days = Gtk.Box(spacing=6)
        self.day_buttons = []
        for name in DAYS:
            btn = Gtk.ToggleButton(label=name[:2])
            btn.get_style_context().add_class("day")
            days.pack_start(btn, False, False, 0)
            self.day_buttons.append(btn)
        office.pack_start(row("Workdays", None, days), False, False, 0)

        arrive = card("Arrival")
        self.arrive_start, self.arrive_end = entry(5), entry(5)
        self.remind_spin = Gtk.SpinButton.new_with_range(1, 60, 1)
        arrive.pack_start(row("Reminder window", "Remind me while I am not checked in (HH:MM, 24 h).",
                              self._span(self.arrive_start, self.arrive_end)), False, False, 0)
        arrive.pack_start(row("Remind every (minutes)", None, self.remind_spin), False, False, 0)

        leave = card("Departure")
        self.leave_start, self.leave_end = entry(5), entry(5)
        leave.pack_start(row("Alarm window", "Ring on lid close, suspend, logout or shutdown while checked in.",
                             self._span(self.leave_start, self.leave_end)), False, False, 0)
        return [office, arrive, leave]

    @staticmethod
    def _span(start, end):
        box = Gtk.Box(spacing=8)
        box.pack_start(start, False, False, 0)
        box.pack_start(label("to", "muted"), False, False, 0)
        box.pack_start(end, False, False, 0)
        return box

    def _alert_cards(self):
        alerts = card("Alerts")
        self.switches = {}
        for name, title, sub in (
                ("morning_reminders", "Check-in reminders", "Notify while I am on office Wi-Fi and not checked in."),
                ("morning_beep", "Beep with reminders", "Short alarm with each check-in reminder."),
                ("lid_alarm", "Lid-close alarm", "Hold suspend and ring when the lid closes while checked in."),
                ("session_alarm", "Logout / shutdown / suspend alarm",
                 "Ring and warn in GNOME's dialog when ending the session while checked in."),
                ("left_wifi_notice", "Left the office", "Notify if I leave office Wi-Fi still checked in.")):
            self.switches[name] = Gtk.Switch()
            alerts.pack_start(row(title, sub, self.switches[name]), False, False, 0)

        sound = card("Alarm sound")
        self.volume = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 10, 100, 5)
        self.volume.set_size_request(220, -1)
        self.volume.set_value_pos(Gtk.PositionType.RIGHT)
        self.ring_spin = Gtk.SpinButton.new_with_range(3, config.MAX_RING_SECONDS, 1)
        sound.pack_start(row("Alarm volume (%)", "Forced even when muted, then restored.", self.volume),
                         False, False, 0)
        sound.pack_start(row("Ring for (seconds)", "The lid alarm suspends after this.", self.ring_spin),
                         False, False, 0)
        sound.pack_start(row("Test", "Plays the alarm for 3 seconds.", button("Test alarm", self._on_test_alarm)),
                         False, False, 0)

        system_card = card("System")
        self.autostart = Gtk.Switch()
        system_card.pack_start(row("Start at login", None, self.autostart), False, False, 0)
        self.version_label = label("", "muted", wrap=True, max_width_chars=60)
        self.check_btn = button("Check for updates", lambda *_: self.app.check_updates())
        system_card.pack_start(row("Version", self.version_label, self.check_btn), False, False, 0)
        return [alerts, sound, system_card]

    # ------------------------------------------------------------ form and autosave

    def _watch_form(self):
        """Autosave: every edit restarts a short timer, then the whole form is validated and saved."""
        for e in (self.url_entry, self.db_entry, self.key_entry, self.ssid_entry,
                  self.arrive_start, self.arrive_end, self.leave_start, self.leave_end):
            e.connect("changed", self._on_changed)
        for w in (self.remind_spin, self.ring_spin, self.volume):
            w.connect("value-changed", self._on_changed)
        for sw in (*self.switches.values(), self.autostart):
            sw.connect("notify::active", self._on_changed)
        for btn in self.day_buttons:
            btn.connect("toggled", self._on_changed)

    def _on_changed(self, widget, *_):
        if self._loading:
            return
        for timer in (self._save_timer, self._done_timer):
            if timer:
                GLib.source_remove(timer)
        self._done_timer = None
        # SpinButton subclasses Entry, so compare the exact type.
        delay = TYPING_DELAY_MS if type(widget) is Gtk.Entry else CLICK_DELAY_MS
        self._save_timer = GLib.timeout_add(delay, self._save)

    def flush_save(self):
        """Save a pending edit right away (window closed or app quitting)."""
        if self._save_timer:
            GLib.source_remove(self._save_timer)
            self._save()

    def _load_form(self, cfg):
        self.url_entry.set_text(cfg.url)
        self.db_entry.set_text(cfg.database)
        self.ssid_entry.set_text(cfg.ssid)
        for widget, value in ((self.arrive_start, cfg.arrive_start), (self.arrive_end, cfg.arrive_end),
                              (self.leave_start, cfg.leave_start), (self.leave_end, cfg.leave_end)):
            widget.set_text(value)
        for i, btn in enumerate(self.day_buttons):
            btn.set_active(i in cfg.workdays)
        self.remind_spin.set_value(cfg.remind_every_min)
        for name, sw in self.switches.items():
            sw.set_active(getattr(cfg, name))
        self.volume.set_value(cfg.alert_volume)
        self.ring_spin.set_value(cfg.ring_seconds)
        self.autostart.set_active(desktop.autostart_enabled())
        self._update_key_state()

    def _read_form(self):
        return config.Config(
            url=self.url_entry.get_text().strip(),
            database=self.db_entry.get_text().strip(),
            ssid=self.ssid_entry.get_text().strip(),
            arrive_start=self.arrive_start.get_text().strip(),
            arrive_end=self.arrive_end.get_text().strip(),
            leave_start=self.leave_start.get_text().strip(),
            leave_end=self.leave_end.get_text().strip(),
            workdays=[i for i, b in enumerate(self.day_buttons) if b.get_active()],
            remind_every_min=self.remind_spin.get_value_as_int(),
            alert_volume=int(self.volume.get_value()),
            ring_seconds=self.ring_spin.get_value_as_int(),
            **{name: sw.get_active() for name, sw in self.switches.items()},
        )

    def _typed_key(self):
        key = self.key_entry.get_text().strip()
        if key and not config.is_api_key(key):
            raise ValueError("API key incomplete: paste the whole key")
        return key

    def _save(self):
        self._save_timer = None
        cfg = self._read_form()
        errors = cfg.validate()
        try:
            key = self._typed_key()
        except ValueError as e:
            errors.append(str(e))
        if errors:
            self.flash("Not saved: " + "  •  ".join(errors), "err")
            return False
        cfg.url = config.check_url(cfg.url)
        self.flash("Saving…", "saving")
        try:
            self.app.apply_settings(cfg, key, self.autostart.get_active())
        except (GLib.Error, OSError) as e:
            self.flash(f"Not saved: {getattr(e, 'message', e)}", "err")
            return False
        if key:
            self._loading = True
            self.key_entry.set_text("")
            self._loading = False
            self._update_key_state()
        self._done_timer = GLib.timeout_add(MIN_SAVING_MS, self._saved)
        return False

    def _saved(self):
        self._done_timer = None
        self.flash("✓  Saved", "ok")
        return False

    def _update_key_state(self):
        saved = bool(self.app.key)
        if self.app.key_locked:
            text = ("A key is saved, but GNOME Keyring is locked (automatic login). "
                    "It loads by itself once you type your password, for example on the lock screen.")
        else:
            text = "A key is saved in GNOME Keyring. Paste a new one to replace it." if saved else "No key saved yet."
        self.key_state.set_text(text)
        self.remove_btn.set_sensitive(saved)

    # ------------------------------------------------------------ buttons

    def _on_remove_key(self, _btn):
        try:
            self.app.remove_key()
        except GLib.Error as e:
            self.flash(f"Could not remove the key: {e.message}", "err")
        self._update_key_state()

    def _on_test(self, _btn):
        cfg = self._read_form()
        try:
            config.check_url(cfg.url)
            key = self._typed_key() or self.app.key
        except ValueError as e:
            self._show_test(str(e), "err")
            return
        if not key:
            self._show_test("Paste an API key first.", "err")
            return
        self.test_btn.set_sensitive(False)
        self._show_test("Connecting…", None)

        def work():
            user, st = odoo_client.check(cfg, key)
            if st.error:
                result = (f"✗ {st.error}", "err")
            else:
                since = f" since {st.since:%H:%M}" if st.since else ""
                result = (f"✓ Connected as {user[1]}. {STATE_TEXT[st.checked_in]}{since}.", "ok")
            GLib.idle_add(done, *result)

        def done(text, kind):
            self._show_test(text, kind)
            self.test_btn.set_sensitive(True)
            return False

        threading.Thread(target=work, daemon=True).start()

    def _show_test(self, text, kind):
        self.test_label.set_text(text)
        set_kind(self.test_label, kind)

    def _on_use_current_wifi(self, _btn):
        try:
            ssids = system.connected_ssids()
        except (OSError, subprocess.SubprocessError):
            ssids = set()
        if ssids:
            self.ssid_entry.set_text(sorted(ssids)[0])
        else:
            self.flash("Not connected to any Wi-Fi.", "err")

    def _on_test_alarm(self, _btn):
        self.app.ringer.start(3, int(self.volume.get_value()))
        self.app.notifier.show("test", "Test alarm", "This is how Attendance Guard alerts you.")
