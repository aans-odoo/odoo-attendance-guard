"""Settings validation and the alert rules."""
import unittest
from datetime import datetime

from attendance_guard import config, rules, system
from attendance_guard.config import Config
from attendance_guard.odoo_client import Status


class Rules(unittest.TestCase):
    cfg = Config()
    thu_morning = datetime(2026, 12, 3, 9, 30).astimezone()
    thu_evening = datetime(2026, 12, 3, 18, 30).astimezone()
    sat_evening = datetime(2026, 12, 5, 18, 30).astimezone()

    def test_checkin_reminder(self):
        out, inn = Status(checked_in=False), Status(checked_in=True)
        self.assertTrue(rules.needs_checkin_reminder(self.cfg, self.thu_morning, out, True))
        self.assertFalse(rules.needs_checkin_reminder(self.cfg, self.thu_morning, inn, True))
        self.assertFalse(rules.needs_checkin_reminder(self.cfg, self.thu_morning, out, False))  # not at office
        self.assertFalse(rules.needs_checkin_reminder(self.cfg, self.thu_morning, Status(), True))  # unknown
        self.assertFalse(rules.needs_checkin_reminder(self.cfg, self.thu_evening, out, True))
        off = Config(morning_reminders=False)
        self.assertFalse(rules.needs_checkin_reminder(off, self.thu_morning, out, True))

    def test_departure_armed(self):
        self.assertTrue(rules.departure_armed(self.cfg, self.thu_evening, Status(checked_in=True), True))
        self.assertTrue(rules.departure_armed(self.cfg, self.thu_evening, Status(), True))  # unknown arms
        self.assertFalse(rules.departure_armed(self.cfg, self.thu_evening, Status(checked_in=False), True))
        self.assertFalse(rules.departure_armed(self.cfg, self.thu_evening, Status(checked_in=True), False))
        self.assertFalse(rules.departure_armed(self.cfg, self.sat_evening, Status(checked_in=True), True))
        self.assertFalse(rules.departure_armed(self.cfg, self.thu_morning, Status(checked_in=True), True))

    def test_fast_poll(self):
        out, inn = Status(checked_in=False), Status(checked_in=True)
        self.assertTrue(rules.needs_fast_poll(self.cfg, self.thu_morning, out, True))
        self.assertFalse(rules.needs_fast_poll(self.cfg, self.thu_morning, inn, True))  # nothing to remind
        self.assertFalse(rules.needs_fast_poll(self.cfg, self.thu_morning, out, False))  # not at office
        self.assertTrue(rules.needs_fast_poll(self.cfg, self.thu_evening, out, True))  # may check in again
        self.assertTrue(rules.needs_fast_poll(self.cfg, self.thu_evening, inn, True))
        self.assertFalse(rules.needs_fast_poll(self.cfg, self.sat_evening, inn, True))
        noon = datetime(2026, 12, 3, 14, 0).astimezone()
        self.assertFalse(rules.needs_fast_poll(self.cfg, noon, inn, True))
        quiet = Config(lid_alarm=False, session_alarm=False)
        self.assertFalse(rules.needs_fast_poll(quiet, self.thu_evening, inn, True))

    def test_window_end_is_exclusive(self):
        at_end = datetime(2026, 12, 3, 20, 0).astimezone()
        self.assertFalse(rules.in_window(at_end, "18:00", "20:00", [3]))


class Settings(unittest.TestCase):
    def test_defaults_are_valid(self):
        self.assertEqual(Config().validate(), [])

    def test_invalid_values(self):
        bad = Config(url="http://evil.example", leave_start="20:00", leave_end="18:00", ring_seconds=60)
        self.assertEqual(len(bad.validate()), 3)
        self.assertTrue(Config(arrive_start="9h").validate())
        self.assertTrue(Config(database="db\r\nX-Evil: 1").validate())  # would be injected as an HTTP header
        self.assertEqual(Config(database="my-db_2.prod").validate(), [])

    def test_check_url(self):
        self.assertEqual(config.check_url(" https://www.odoo.com/ "), "https://www.odoo.com")
        self.assertEqual(config.check_url("http://localhost:8069"), "http://localhost:8069")
        for bad in ("http://odoo.com", "https://u:p@odoo.com", "https://odoo.com?x=1", "ftp://odoo.com", "odoo.com"):
            with self.assertRaises(ValueError, msg=bad):
                config.check_url(bad)

    def test_api_key_format(self):
        hex40 = "0123456789abcdef" * 2 + "01234567"
        for good in (hex40, f"{hex40}_oak", f"ro_{hex40}_oak"):
            self.assertTrue(config.is_api_key(good), good)
        for bad in (hex40[:-1], hex40.upper(), f"{hex40} ", "", "abc123"):
            self.assertFalse(config.is_api_key(bad), bad)


class Volume(unittest.TestCase):
    def test_parse_volume(self):
        out = "Volume: front-left: 65536 / 100% / 0.00 dB,   front-right: 65536 / 100% / 0.00 dB"
        self.assertEqual(system.parse_volume(out), 100)
        self.assertEqual(system.parse_volume("Volume: mono: 19661 /  30% / -31.37 dB"), 30)
        self.assertIsNone(system.parse_volume(""))


if __name__ == "__main__":
    unittest.main()
