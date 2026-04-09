"""
tests/test_monitor.py — Integration-style tests for monitor.py logic.

Uses an in-memory SQLite DB so nothing persists to disk.
"""

import sqlite3
import unittest
from unittest.mock import patch, MagicMock

import monitor


def make_conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(monitor.SCHEMA)
    conn.commit()
    return conn


class TestDatabase(unittest.TestCase):
    def test_save_and_retrieve_check(self):
        conn = make_conn()
        result = {"ok": True, "detail": "HTTP 200 in 50ms", "value": 50}
        monitor.save_check(conn, "nginx", "http", result)
        conn.commit()

        row = conn.execute("SELECT * FROM checks WHERE service_name='nginx'").fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["ok"], 1)
        self.assertEqual(row["detail"], "HTTP 200 in 50ms")

    def test_state_tracking(self):
        conn = make_conn()

        # First run — no prior state
        last = monitor.get_last_state(conn, "nginx", "http")
        self.assertIsNone(last)

        monitor.update_state(conn, "nginx", "http", ok=True)
        conn.commit()

        last = monitor.get_last_state(conn, "nginx", "http")
        self.assertIsNotNone(last)
        self.assertTrue(last[0])

        # Transition to down
        monitor.update_state(conn, "nginx", "http", ok=False)
        conn.commit()

        last = monitor.get_last_state(conn, "nginx", "http")
        self.assertFalse(last[0])

    def test_prune_old_checks(self):
        conn = make_conn()
        # Insert an old record manually
        conn.execute(
            "INSERT INTO checks (service_name, check_type, ok, detail, value, checked_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            ("nginx", "http", 1, "old", None, "2000-01-01T00:00:00+00:00"),
        )
        conn.commit()
        monitor.prune_old_checks(conn, keep_days=30)
        conn.commit()
        count = conn.execute("SELECT COUNT(*) FROM checks").fetchone()[0]
        self.assertEqual(count, 0)


class TestRunCheck(unittest.TestCase):
    @patch("monitor.check_http")
    def test_dispatch_http(self, mock_check):
        mock_check.return_value = {"ok": True, "detail": "HTTP 200", "value": 10}
        result = monitor.run_check({"type": "http", "url": "http://example.com"})
        mock_check.assert_called_once_with(url="http://example.com", timeout=10, expected_status=200)
        self.assertTrue(result["ok"])

    @patch("monitor.check_port")
    def test_dispatch_port(self, mock_check):
        mock_check.return_value = {"ok": True, "detail": "Port 22 open", "value": 5}
        result = monitor.run_check({"type": "port", "host": "192.168.1.1", "port": 22})
        mock_check.assert_called_once_with(host="192.168.1.1", port=22, timeout=5)

    @patch("monitor.check_docker")
    def test_dispatch_docker(self, mock_check):
        mock_check.return_value = {"ok": True, "detail": "Container running", "value": "running"}
        result = monitor.run_check({"type": "docker", "container": "nginx"})
        mock_check.assert_called_once_with(container="nginx")

    def test_unknown_type(self):
        result = monitor.run_check({"type": "foobar"})
        self.assertFalse(result["ok"])
        self.assertIn("Unknown", result["detail"])


if __name__ == "__main__":
    unittest.main()
