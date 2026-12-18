"""Attendance parsing and the JSON-2 client, against a local fake Odoo server."""
import json
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

from attendance_guard import odoo_client
from attendance_guard.config import Config

UTC = timezone.utc


def utc(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


class BuildStatus(unittest.TestCase):
    def test_open_attendance(self):
        now = utc("2026-12-03 12:00").astimezone()
        rows = [{"check_in": "2026-12-03 10:00:00", "check_out": False},
                {"check_in": "2026-12-03 07:00:00", "check_out": "2026-12-03 09:00:00"}]
        st = odoo_client.build_status(rows, now)
        self.assertTrue(st.checked_in)
        self.assertEqual(st.since, utc("2026-12-03 10:00"))
        self.assertEqual(st.worked, timedelta(hours=4))
        self.assertEqual(len(st.segments), 2)

    def test_advance_between_polls(self):
        now = utc("2026-12-03 12:00").astimezone()
        st = odoo_client.build_status([{"check_in": "2026-12-03 10:00:00", "check_out": False}], now)
        st.advance(now + timedelta(minutes=30))
        self.assertEqual(st.worked, timedelta(hours=2, minutes=30))
        self.assertEqual(st.segments[-1][1], now + timedelta(minutes=30))
        out = odoo_client.build_status([{"check_in": "2026-12-03 07:00:00",
                                         "check_out": "2026-12-03 09:00:00"}], now)
        out.advance(now + timedelta(hours=1))
        self.assertEqual(out.worked, timedelta(hours=2))  # checked out: no change

    def test_checked_out_and_empty(self):
        now = utc("2026-12-03 12:00").astimezone()
        st = odoo_client.build_status([{"check_in": "2026-12-03 07:00:00", "check_out": "2026-12-03 09:30:00"}], now)
        self.assertIs(st.checked_in, False)
        self.assertIsNone(st.since)
        self.assertEqual(st.worked, timedelta(hours=2, minutes=30))
        self.assertIs(odoo_client.build_status([], now).checked_in, False)

    def test_open_since_yesterday_is_clipped_to_today(self):
        now = datetime(2026, 12, 3, 1, 0).astimezone()
        yesterday = (now - timedelta(hours=3)).astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")
        st = odoo_client.build_status([{"check_in": yesterday, "check_out": False}], now)
        self.assertTrue(st.checked_in)
        self.assertEqual(st.worked, timedelta(hours=1))


class FakeOdoo(BaseHTTPRequestHandler):
    calls = []
    replies = {
        "/json/2/res.users/context_get": {"uid": 7, "lang": "en_US", "tz": "UTC"},
        "/json/2/res.users/read": [{"id": 7, "name": "Jane Doe"}],
        "/json/2/hr.attendance/search_read": [{"check_in": "2026-12-03 08:00:00", "check_out": False}],
    }

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOdoo.calls.append((self.path, self.headers.get("Authorization"), self.headers.get("X-Odoo-Database"), body))
        if self.path.startswith("/redirect/"):
            self.send_response(303)
            self.send_header("Location", "https://evil.example/steal")
            self.end_headers()
        elif self.path.startswith("/garbage/"):
            self._reply(200, ["not", "a", "dict"])
        elif self.headers.get("Authorization") != "bearer good-key":
            self._reply(401, {"name": "AccessDenied", "message": "nope"})
        else:
            self._reply(200, self.replies[self.path])

    def _reply(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class Client(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeOdoo)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://localhost:{cls.server.server_port}"
        cls.cfg = Config(url=cls.base, database="mydb")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        FakeOdoo.calls.clear()

    def test_check_reads_own_attendance(self):
        user, st = odoo_client.check(self.cfg, "good-key")
        self.assertEqual(user, (7, "Jane Doe"))
        self.assertTrue(st.checked_in)
        self.assertEqual(st.error, "")
        _path, auth, db, body = FakeOdoo.calls[-1]
        self.assertEqual((auth, db), ("bearer good-key", "mydb"))
        self.assertEqual(body["domain"][0], ["employee_id.user_id", "=", 7])
        self.assertEqual(body["domain"][1:], ["|", ["check_in", ">=", body["domain"][2][2]], ["check_out", "=", False]])

    def test_known_user_skips_whoami(self):
        odoo_client.check(self.cfg, "good-key", user=(7, "Jane Doe"))
        self.assertEqual([c[0] for c in FakeOdoo.calls], ["/json/2/hr.attendance/search_read"])

    def test_bad_key(self):
        _user, st = odoo_client.check(self.cfg, "bad-key")
        self.assertIsNone(st.checked_in)
        self.assertIn("API key rejected", st.error)

    def test_redirect_is_never_followed(self):
        _user, st = odoo_client.check(Config(url=self.base + "/redirect"), "good-key")
        self.assertIn("redirects to https://evil.example", st.error)
        self.assertEqual(len(FakeOdoo.calls), 1)  # the key was not sent anywhere else

    def test_malformed_answer_does_not_raise(self):
        with self.assertLogs("attendance_guard.odoo_client", "ERROR"):
            _user, st = odoo_client.check(Config(url=self.base + "/garbage"), "good-key")
        self.assertEqual(st.error, "Unexpected answer from Odoo")

    def test_unreachable(self):
        with self.assertRaisesRegex(odoo_client.OdooError, "Cannot reach"):
            odoo_client.call(Config(url="http://localhost:1"), "k", "res.users", "context_get", {}, timeout=2)


if __name__ == "__main__":
    unittest.main()
