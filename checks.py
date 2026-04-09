"""
checks.py — Individual health check implementations for homelab-monitor.

Each check function returns a dict:
  {
    "ok": bool,
    "detail": str,       # human-readable result
    "value": any,        # raw measurement (latency, days_remaining, etc.)
  }
"""

import socket
import ssl
import subprocess
import time
import datetime
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError


# ---------------------------------------------------------------------------
# HTTP / HTTPS
# ---------------------------------------------------------------------------

def check_http(url: str, timeout: int = 10, expected_status: int = 200) -> dict:
    """Perform an HTTP/HTTPS GET and check the response status code."""
    try:
        req = Request(url, headers={"User-Agent": "homelab-monitor/1.0"})
        start = time.monotonic()
        with urlopen(req, timeout=timeout) as resp:
            elapsed_ms = int((time.monotonic() - start) * 1000)
            status = resp.status
            ok = status == expected_status
            return {
                "ok": ok,
                "detail": f"HTTP {status} in {elapsed_ms}ms",
                "value": elapsed_ms,
            }
    except HTTPError as exc:
        return {"ok": False, "detail": f"HTTP error {exc.code}: {exc.reason}", "value": None}
    except URLError as exc:
        return {"ok": False, "detail": f"URL error: {exc.reason}", "value": None}
    except Exception as exc:
        return {"ok": False, "detail": f"Error: {exc}", "value": None}


# ---------------------------------------------------------------------------
# TCP port
# ---------------------------------------------------------------------------

def check_port(host: str, port: int, timeout: int = 5) -> dict:
    """Check whether a TCP port is open."""
    try:
        start = time.monotonic()
        with socket.create_connection((host, port), timeout=timeout):
            elapsed_ms = int((time.monotonic() - start) * 1000)
        return {
            "ok": True,
            "detail": f"Port {port} open ({elapsed_ms}ms)",
            "value": elapsed_ms,
        }
    except (socket.timeout, ConnectionRefusedError, OSError) as exc:
        return {"ok": False, "detail": f"Port {port} unreachable: {exc}", "value": None}


# ---------------------------------------------------------------------------
# SSL certificate expiry
# ---------------------------------------------------------------------------

def check_ssl(host: str, port: int = 443, warn_days: int = 30, timeout: int = 10) -> dict:
    """Check SSL cert validity and days until expiry."""
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                cert = ssock.getpeercert()
        not_after = cert.get("notAfter", "")
        # e.g. "Apr  9 12:00:00 2026 GMT"
        expiry = datetime.datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(
            tzinfo=datetime.timezone.utc
        )
        now = datetime.datetime.now(datetime.timezone.utc)
        days_remaining = (expiry - now).days
        ok = days_remaining >= warn_days
        detail = f"SSL cert expires in {days_remaining} days ({expiry.strftime('%Y-%m-%d')})"
        if not ok:
            detail += f" — WARNING: less than {warn_days} days remaining"
        return {"ok": ok, "detail": detail, "value": days_remaining}
    except ssl.SSLCertVerificationError as exc:
        return {"ok": False, "detail": f"SSL verification failed: {exc}", "value": None}
    except Exception as exc:
        return {"ok": False, "detail": f"SSL check error: {exc}", "value": None}


# ---------------------------------------------------------------------------
# Ping (ICMP round-trip time)
# ---------------------------------------------------------------------------

def check_ping(host: str, count: int = 3, timeout: int = 5) -> dict:
    """Ping a host and return average RTT in ms."""
    try:
        result = subprocess.run(
            ["ping", "-c", str(count), "-W", str(timeout), host],
            capture_output=True,
            text=True,
            timeout=timeout * count + 5,
        )
        if result.returncode != 0:
            return {"ok": False, "detail": f"Ping failed (host unreachable)", "value": None}

        # Parse "rtt min/avg/max/mdev = 0.123/0.456/0.789/0.111 ms"
        for line in result.stdout.splitlines():
            if "rtt" in line or "round-trip" in line:
                parts = line.split("=")[-1].strip().split("/")
                avg_rtt = float(parts[1])
                return {
                    "ok": True,
                    "detail": f"Ping RTT avg {avg_rtt:.1f}ms",
                    "value": avg_rtt,
                }
        return {"ok": True, "detail": "Ping OK (could not parse RTT)", "value": None}
    except subprocess.TimeoutExpired:
        return {"ok": False, "detail": "Ping timed out", "value": None}
    except FileNotFoundError:
        return {"ok": False, "detail": "ping command not found", "value": None}
    except Exception as exc:
        return {"ok": False, "detail": f"Ping error: {exc}", "value": None}


# ---------------------------------------------------------------------------
# Docker container status
# ---------------------------------------------------------------------------

def check_docker(container: str) -> dict:
    """
    Check whether a Docker container is running.

    Uses `docker inspect` — requires the docker CLI and appropriate permissions.
    """
    try:
        result = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Status}}", container],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            stderr = result.stderr.strip()
            return {
                "ok": False,
                "detail": f"Container '{container}' not found or docker error: {stderr}",
                "value": None,
            }
        status = result.stdout.strip()
        ok = status == "running"
        return {
            "ok": ok,
            "detail": f"Container '{container}' is {status}",
            "value": status,
        }
    except FileNotFoundError:
        return {"ok": False, "detail": "docker CLI not found", "value": None}
    except Exception as exc:
        return {"ok": False, "detail": f"Docker check error: {exc}", "value": None}
