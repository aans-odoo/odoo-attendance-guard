"""When to remind and when to arm the departure alarm. Pure functions: easy to test, no side effects."""
from .config import parse_hm


def in_window(now, start, end, workdays):
    """True on a workday between start (inclusive) and end (exclusive), 'HH:MM' local time."""
    return now.weekday() in workdays and parse_hm(start) <= now.time() < parse_hm(end)


def needs_checkin_reminder(cfg, now, status, on_wifi):
    return (cfg.morning_reminders and on_wifi and status.checked_in is False
            and in_window(now, cfg.arrive_start, cfg.arrive_end, cfg.workdays))


def departure_armed(cfg, now, status, on_wifi):
    # Unknown state also arms: a missed checkout costs more than one needless ring.
    return (on_wifi and status.checked_in is not False
            and in_window(now, cfg.leave_start, cfg.leave_end, cfg.workdays))


def needs_fast_poll(cfg, now, status, on_wifi):
    """Poll Odoo every minute only while a reminder or the departure alarm depends on the answer."""
    reminding = (cfg.morning_reminders and status.checked_in is not True
                 and in_window(now, cfg.arrive_start, cfg.arrive_end, cfg.workdays))
    guarding = ((cfg.lid_alarm or cfg.session_alarm)
                and in_window(now, cfg.leave_start, cfg.leave_end, cfg.workdays))
    return on_wifi and (reminding or guarding)
