"""
tests/test_alerts.py — Unit tests for the Telegram alerter.
"""

import json
import unittest
from unittest.mock import patch, MagicMock
import urllib.error

from alerts import TelegramAlerter, build_alerter


class TestTelegramAlerter(unittest.TestCase):
    def setUp(self):
        self.alerter = TelegramAlerter(token="TEST_TOKEN", chat_id="12345")

    @patch("alerts.urllib.request.urlopen")
    def test_send_success(self, mock_urlopen):
        resp = MagicMock()
        resp.read.return_value = json.dumps({"ok": True}).encode()
        resp.__enter__ = lambda s: s
        resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = resp

        result = self.alerter.send("Test message")
        self.assertTrue(result)

    @patch("alerts.urllib.request.urlopen")
    def test_send_api_error(self, mock_urlopen):
        resp = MagicMock()
        resp.read.return_value = json.dumps({"ok": False, "description": "Bad token"}).encode()
        resp.__enter__ = lambda s: s
        resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = resp

        result = self.alerter.send("Test message")
        self.assertFalse(result)

    @patch("alerts.urllib.request.urlopen")
    def test_send_network_error(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.URLError("Network unreachable")
        result = self.alerter.send("Test message")
        self.assertFalse(result)

    @patch.object(TelegramAlerter, "send", return_value=True)
    def test_alert_down(self, mock_send):
        self.alerter.alert_down("Nginx", "http", "HTTP 503")
        mock_send.assert_called_once()
        text = mock_send.call_args[0][0]
        self.assertIn("DOWN", text)
        self.assertIn("Nginx", text)

    @patch.object(TelegramAlerter, "send", return_value=True)
    def test_alert_up(self, mock_send):
        self.alerter.alert_up("Nginx", "http", "HTTP 200 in 45ms")
        mock_send.assert_called_once()
        text = mock_send.call_args[0][0]
        self.assertIn("RECOVERED", text)

    @patch.object(TelegramAlerter, "send", return_value=True)
    def test_send_summary(self, mock_send):
        results = [
            {"name": "Nginx", "ok": True, "detail": "HTTP 200 in 12ms"},
            {"name": "Plex", "ok": False, "detail": "Port 32400 unreachable"},
        ]
        self.alerter.send_summary(results)
        mock_send.assert_called_once()
        text = mock_send.call_args[0][0]
        self.assertIn("1/2", text)  # 1 down out of 2


class TestBuildAlerter(unittest.TestCase):
    def test_valid_config(self):
        cfg = {"telegram": {"token": "abc123", "chat_id": "99999"}}
        alerter = build_alerter(cfg)
        self.assertIsNotNone(alerter)
        self.assertEqual(alerter.token, "abc123")

    def test_missing_token(self):
        cfg = {"telegram": {"token": "", "chat_id": "99999"}}
        alerter = build_alerter(cfg)
        self.assertIsNone(alerter)

    def test_missing_config(self):
        alerter = build_alerter({})
        self.assertIsNone(alerter)


if __name__ == "__main__":
    unittest.main()
