# 🖥️ homelab-monitor

A lightweight, cron-friendly homelab infrastructure monitor written in Python.

**No bloated stack. No cloud dependency. No server required.**

- ✅ HTTP/HTTPS health checks
- 🔌 TCP port checks
- 🔒 SSL certificate expiry warnings
- 📡 Ping / ICMP round-trip time
- 🐳 Docker container status
- 📲 Telegram alerts on state change (down & recovery)
- 🗄️ SQLite history log
- 📄 Static HTML status page (no web server required)
- ⏰ Cron-friendly — run every 5 minutes, alerts only on changes

---

## Quick Start

```bash
git clone https://github.com/cbdonohue/homelab-monitor
cd homelab-monitor

# Install the only dependency (PyYAML)
pip install -r requirements.txt

# Configure
cp config.yaml.example config.yaml
$EDITOR config.yaml

# Run once
python monitor.py

# Or with explicit config path
python monitor.py -c /etc/homelab-monitor/config.yaml
```

---

## Cron Setup

Add to your crontab (`crontab -e`):

```cron
*/5 * * * * /path/to/venv/bin/python /opt/homelab-monitor/monitor.py -c /opt/homelab-monitor/config.yaml >> /var/log/homelab-monitor.log 2>&1
```

Alerts are only sent when a service **changes state** — no spam, no noise.

---

## Configuration

### `config.yaml` structure

```yaml
# Telegram alerts
telegram:
  token: "YOUR_BOT_TOKEN"    # from @BotFather
  chat_id: "YOUR_CHAT_ID"    # your Telegram user or group ID

# Database
database:
  path: "monitor.db"
  keep_days: 30              # auto-prune history older than N days

# HTML report
report:
  output_path: "/var/www/html/status/index.html"

# Services
services:
  - name: "Nginx"
    checks:
      - type: http
        url: "http://192.168.1.10"
        expected_status: 200
        timeout: 10
```

See [`config.yaml.example`](config.yaml.example) for a full annotated reference with all check types.

---

## Check Types

### `http` / `https` — HTTP health check

```yaml
- type: http
  url: "http://192.168.1.10:8080/health"
  expected_status: 200   # default: 200
  timeout: 10            # seconds, default: 10
```

### `port` — TCP port open check

```yaml
- type: port
  host: "192.168.1.10"
  port: 22
  timeout: 5
```

### `ssl` — SSL certificate expiry

```yaml
- type: ssl
  host: "cloud.example.com"
  port: 443              # default: 443
  warn_days: 30          # alert if cert expires in <30 days
  timeout: 10
```

### `ping` — ICMP round-trip time

```yaml
- type: ping
  host: "192.168.1.1"
  count: 3               # ping packets, default: 3
  timeout: 5
```

### `docker` — Container running check

```yaml
- type: docker
  container: "portainer" # exact container name
```

Requires `docker` CLI accessible (add your user to the `docker` group or run as root).

---

## Telegram Setup

1. Message [@BotFather](https://t.me/BotFather) → `/newbot` → copy the token
2. Get your chat ID: message [@userinfobot](https://t.me/userinfobot)
3. Add both to `config.yaml` under `telegram:`

Alert messages look like:

```
🔴 DOWN — 🌐 Nginx
Connection refused: [Errno 111] Connection refused

✅ RECOVERED — 🌐 Nginx
HTTP 200 in 34ms
```

---

## HTML Status Page

Set `report.output_path` in config and a static `index.html` is generated on every run.

Features:
- Dark theme, responsive grid layout
- Per-service uptime percentage bar
- 48-check history dots (green/red)
- Auto-refreshes every 5 minutes
- Zero JavaScript frameworks

Serve it with anything: Nginx, Caddy, Apache, Python's `http.server`, or just open the file directly.

```bash
# Quick preview
python -m http.server 8000 --directory /var/www/html/status/
```

Or generate without running checks:

```bash
python monitor.py --report-only
```

---

## CLI Options

```
usage: monitor.py [-h] [-c CONFIG] [--report-only] [--summary] [-v]

options:
  -c CONFIG, --config CONFIG   Path to config.yaml (default: config.yaml)
  --report-only                Regenerate HTML from existing history, skip checks
  --summary                    Send a full Telegram summary of current states
  -v, --verbose                Debug logging
```

---

## Running Tests

```bash
python -m pytest tests/ -v
# or without pytest:
python -m unittest discover tests/
```

Tests use mocking and require no real network or Docker access.

---

## Project Structure

```
homelab-monitor/
├── monitor.py              # Main entry point
├── checks.py               # Check implementations (HTTP, port, SSL, ping, Docker)
├── alerts.py               # Telegram alerter
├── report.py               # Static HTML generator
├── config.yaml.example     # Annotated config reference
├── requirements.txt        # PyYAML only
└── tests/
    ├── test_checks.py
    ├── test_alerts.py
    └── test_monitor.py
```

---

## Exit Codes

| Code | Meaning |
|------|---------|
| `0`  | All checks passed |
| `2`  | One or more checks failed |
| `1`  | Fatal error (config missing, etc.) |

Useful for shell scripting or monitoring cron job exit status.

---

## Requirements

- Python 3.10+
- PyYAML (`pip install pyyaml`)
- `ping` command available (standard on Linux/macOS)
- `docker` CLI (optional, for container checks)

---

## License

MIT
