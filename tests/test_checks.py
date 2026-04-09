"""
tests/test_checks.py — Unit tests for check functions.

These tests use mocking so they run without real network access.
"""

import ssl
import socket
import unittest
from unittest.mock import patch, MagicMock, call
import subprocess

from checks import check_http, check_port, check_ssl, check_ping, check_docker


class TestCheckHttp(unittest.TestCase):
    @patch("checks.urlopen")
    def test_ok_200(self, mock_urlopen):
        resp = MagicMock()
        resp.status = 200
        resp.__enter__ = lambda s: s
        resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = resp

        result = check_http("http://example.com")
        self.assertTrue(result["ok"])
        self.assertIn("200", result["detail"])

    @patch("checks.urlopen")
    def test_wrong_status(self, mock_urlopen):
        from urllib.error import HTTPError
        mock_urlopen.side_effect = HTTPError(
            url="http://example.com", code=503,
            msg="Service Unavailable", hdrs=None, fp=None,
        )
        result = check_http("http://example.com", expected_status=200)
        self.assertFalse(result["ok"])
        self.assertIn("503", result["detail"])

    @patch("checks.urlopen")
    def test_connection_error(self, mock_urlopen):
        from urllib.error import URLError
        mock_urlopen.side_effect = URLError("Connection refused")
        result = check_http("http://example.com")
        self.assertFalse(result["ok"])


class TestCheckPort(unittest.TestCase):
    @patch("checks.socket.create_connection")
    def test_port_open(self, mock_conn):
        mock_conn.return_value.__enter__ = MagicMock(return_value=MagicMock())
        mock_conn.return_value.__exit__ = MagicMock(return_value=False)
        result = check_port("192.168.1.1", 22)
        self.assertTrue(result["ok"])
        self.assertIn("22", result["detail"])

    @patch("checks.socket.create_connection")
    def test_port_closed(self, mock_conn):
        mock_conn.side_effect = ConnectionRefusedError("Connection refused")
        result = check_port("192.168.1.1", 9999)
        self.assertFalse(result["ok"])

    @patch("checks.socket.create_connection")
    def test_port_timeout(self, mock_conn):
        mock_conn.side_effect = socket.timeout("timed out")
        result = check_port("10.0.0.1", 80)
        self.assertFalse(result["ok"])


class TestCheckSsl(unittest.TestCase):
    @patch("checks.socket.create_connection")
    @patch("checks.ssl.create_default_context")
    def test_ssl_valid(self, mock_ctx_factory, mock_conn):
        mock_sock = MagicMock()
        mock_conn.return_value.__enter__ = MagicMock(return_value=mock_sock)
        mock_conn.return_value.__exit__ = MagicMock(return_value=False)

        mock_ctx = MagicMock()
        mock_ctx_factory.return_value = mock_ctx

        mock_ssl_sock = MagicMock()
        mock_ssl_sock.getpeercert.return_value = {"notAfter": "Jan  1 00:00:00 2099 GMT"}
        mock_ctx.wrap_socket.return_value.__enter__ = MagicMock(return_value=mock_ssl_sock)
        mock_ctx.wrap_socket.return_value.__exit__ = MagicMock(return_value=False)

        result = check_ssl("example.com")
        self.assertTrue(result["ok"])
        self.assertGreater(result["value"], 30)

    @patch("checks.socket.create_connection")
    @patch("checks.ssl.create_default_context")
    def test_ssl_expiring_soon(self, mock_ctx_factory, mock_conn):
        import datetime
        near_expiry = (
            datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=10)
        ).strftime("%b %d %H:%M:%S %Y GMT")

        mock_sock = MagicMock()
        mock_conn.return_value.__enter__ = MagicMock(return_value=mock_sock)
        mock_conn.return_value.__exit__ = MagicMock(return_value=False)

        mock_ctx = MagicMock()
        mock_ctx_factory.return_value = mock_ctx

        mock_ssl_sock = MagicMock()
        mock_ssl_sock.getpeercert.return_value = {"notAfter": near_expiry}
        mock_ctx.wrap_socket.return_value.__enter__ = MagicMock(return_value=mock_ssl_sock)
        mock_ctx.wrap_socket.return_value.__exit__ = MagicMock(return_value=False)

        result = check_ssl("example.com", warn_days=30)
        self.assertFalse(result["ok"])
        self.assertLess(result["value"], 30)


class TestCheckPing(unittest.TestCase):
    @patch("checks.subprocess.run")
    def test_ping_ok(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout=(
                "PING 1.1.1.1 (1.1.1.1) 56(84) bytes of data.\n"
                "3 packets transmitted, 3 received, 0% packet loss\n"
                "rtt min/avg/max/mdev = 1.234/2.345/3.456/0.111 ms\n"
            ),
        )
        result = check_ping("1.1.1.1")
        self.assertTrue(result["ok"])
        self.assertAlmostEqual(result["value"], 2.345)

    @patch("checks.subprocess.run")
    def test_ping_fail(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stdout="")
        result = check_ping("10.0.0.99")
        self.assertFalse(result["ok"])

    @patch("checks.subprocess.run")
    def test_ping_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="ping", timeout=5)
        result = check_ping("10.0.0.99")
        self.assertFalse(result["ok"])


class TestCheckDocker(unittest.TestCase):
    @patch("checks.subprocess.run")
    def test_container_running(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="running\n", stderr="")
        result = check_docker("nginx")
        self.assertTrue(result["ok"])
        self.assertIn("running", result["detail"])

    @patch("checks.subprocess.run")
    def test_container_stopped(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="exited\n", stderr="")
        result = check_docker("nginx")
        self.assertFalse(result["ok"])
        self.assertIn("exited", result["detail"])

    @patch("checks.subprocess.run")
    def test_container_not_found(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout="",
            stderr="Error: No such container: nginx\n",
        )
        result = check_docker("nginx")
        self.assertFalse(result["ok"])

    @patch("checks.subprocess.run")
    def test_docker_not_installed(self, mock_run):
        mock_run.side_effect = FileNotFoundError
        result = check_docker("nginx")
        self.assertFalse(result["ok"])
        self.assertIn("not found", result["detail"])


if __name__ == "__main__":
    unittest.main()
