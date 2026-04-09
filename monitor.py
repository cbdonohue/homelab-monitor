#!/usr/bin/env python3
"""
monitor.py — Main entry point for homelab-monitor.

Run this script from cron every 5 minutes:
    */5 * * * * /path/to/venv/bin/python /opt/homelab-monitor/monitor.py

It will:
  1. Load config.yaml
  2. Run all configured checks
  3. Compare results against the last known state (stored in SQLite)
  4. Send Telegram alerts only when state changes (down→up or up→down)
  5. Persist results to SQLite for history / reporting
  6. Regenerate the static HTML status page (if output_path is configured)
"""

import argparse
import logging
import sqlite3
import sys
import datetime
from pathlib import Path

import yaml

from checks import check_http, check_port, check_ssl, check_ping, check_docker
from alerts import build_alerter
from report import generate_report

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("monitor")


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    service_name TEXT    NOT NULL,
    check_type   TEXT    NOT NULL,
    ok           INTEGER NOT NULL,   -- 0 or 1
    detail       TEXT,
    value        REAL,
    checked_at   TEXT    NOT NULL    -- ISO-8601 UTC
);

CREATE TABLE IF NOT EXISTS state (
    service_name TEXT NOT NULL,
    check_type   TEXT NOT NULL,
    ok           INTEGER NOT NULL,
    changed_at   TEXT NOT NULL,
    PRIMARY KEY (service_name, check_type)
);

CREATE INDEX IF NOT EXISTS idx_checks_service
    ON checks (service_name, check_type, checked_at DESC);
"""


def open_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def get_last_state(conn: sqlite3.Connection, service_name: str, check_type: str):
    """Return last known (ok, changed_at) or None."""
    row = conn.execute(
        "SELECT ok, changed_at FROM state WHERE service_name=? AND check_type=?",
        (service_name, check_type),
    ).fetchone()
    return (bool(row["ok"]), row["changed_at"]) if row else None


def save_check(conn: sqlite3.Connection, service_name: str, check_type: str, result: dict):
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO checks (service_name, check_type, ok, detail, value, checked_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            service_name,
            check_type,
            1 if result["ok"] else 0,
            result.get("detail", ""),
            result.get("value"),
            now,
        ),
    )


def update_state(conn: sqlite3.Connection, service_name: str, check_type: str, ok: bool):
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO state (service_name, check_type, ok, changed_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(service_name, check_type) DO UPDATE SET
            ok=excluded.ok, changed_at=excluded.changed_at
        """,
        (service_name, check_type, 1 if ok else 0, now),
    )


def prune_old_checks(conn: sqlite3.Connection, keep_days: int):
    cutoff = (
        datetime.datetime.now(datetime.timezone.utc)
        - datetime.timedelta(days=keep_days)
    ).isoformat()
    conn.execute("DELETE FROM checks WHERE checked_at < ?", (cutoff,))


# ---------------------------------------------------------------------------
# Check dispatch
# ---------------------------------------------------------------------------

def run_check(check_cfg: dict) -> dict:
    """Dispatch a single check from its config dict and return the result."""
    ctype = check_cfg.get("type", "").lower()

    if ctype in ("http", "https"):
        return check_http(
            url=check_cfg["url"],
            timeout=check_cfg.get("timeout", 10),
            expected_status=check_cfg.get("expected_status", 200),
        )

    elif ctype == "port":
        return check_port(
            host=check_cfg["host"],
            port=int(check_cfg["port"]),
            timeout=check_cfg.get("timeout", 5),
        )

    elif ctype == "ssl":
        host = check_cfg.get("host") or check_cfg.get("url", "").split("/")[-1]
        return check_ssl(
            host=host,
            port=int(check_cfg.get("port", 443)),
            warn_days=check_cfg.get("warn_days", 30),
            timeout=check_cfg.get("timeout", 10),
        )

    elif ctype == "ping":
        return check_ping(
            host=check_cfg["host"],
            count=check_cfg.get("count", 3),
            timeout=check_cfg.get("timeout", 5),
        )

    elif ctype == "docker":
        return check_docker(container=check_cfg["container"])

    else:
        return {"ok": False, "detail": f"Unknown check type: '{ctype}'", "value": None}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def load_config(config_path: str) -> dict:
    with open(config_path) as f:
        cfg = yaml.safe_load(f)
    if not isinstance(cfg, dict):
        raise ValueError("config.yaml must be a YAML mapping")
    return cfg


def main(argv=None):
    parser = argparse.ArgumentParser(description="Homelab infrastructure monitor")
    parser.add_argument(
        "-c", "--config",
        default="config.yaml",
        help="Path to config.yaml (default: config.yaml)",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Skip checks; just regenerate the HTML report from existing history",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Send a Telegram summary of all current states",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Debug logging",
    )
    args = parser.parse_args(argv)

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # -- Load config
    try:
        cfg = load_config(args.config)
    except FileNotFoundError:
        logger.error("Config file not found: %s", args.config)
        sys.exit(1)
    except Exception as exc:
        logger.error("Failed to load config: %s", exc)
        sys.exit(1)

    db_path = cfg.get("database", {}).get("path", "monitor.db")
    output_html = cfg.get("report", {}).get("output_path")
    keep_days = cfg.get("database", {}).get("keep_days", 30)

    conn = open_db(db_path)
    alerter = build_alerter(cfg)

    if args.report_only:
        if output_html:
            logger.info("Regenerating HTML report → %s", output_html)
            generate_report(db_path, output_html)
        else:
            logger.warning("report.output_path not set in config — nothing to do")
        conn.close()
        return

    services = cfg.get("services", [])
    if not services:
        logger.warning("No services defined in config")
        conn.close()
        return

    all_results = []

    for svc in services:
        name = svc.get("name", "unnamed")
        checks = svc.get("checks", [])

        for check_cfg in checks:
            ctype = check_cfg.get("type", "unknown")
            logger.info("Checking [%s] %s …", ctype, name)

            try:
                result = run_check(check_cfg)
            except Exception as exc:
                result = {"ok": False, "detail": f"Unhandled exception: {exc}", "value": None}
                logger.exception("Check raised an exception for %s / %s", name, ctype)

            ok = result["ok"]
            detail = result.get("detail", "")
            logger.info("  → %s | %s", "OK" if ok else "FAIL", detail)

            # Save to history
            save_check(conn, name, ctype, result)

            # State-change detection
            last = get_last_state(conn, name, ctype)
            state_changed = last is None or bool(last[0]) != ok

            if state_changed:
                update_state(conn, name, ctype, ok)
                conn.commit()

                if alerter:
                    if not ok:
                        alerter.alert_down(name, ctype, detail)
                    elif last is not None:
                        # Recovered (not first run)
                        alerter.alert_up(name, ctype, detail)
            else:
                conn.commit()

            all_results.append({"name": name, "check_type": ctype, "ok": ok, "detail": detail})

    # Optional: send full summary
    if args.summary and alerter:
        alerter.send_summary(all_results)

    # Prune old history
    prune_old_checks(conn, keep_days)
    conn.commit()
    conn.close()

    # Regenerate HTML report
    if output_html:
        logger.info("Generating HTML report → %s", output_html)
        try:
            generate_report(db_path, output_html)
        except Exception as exc:
            logger.error("Report generation failed: %s", exc)

    # Exit with non-zero if any check failed (useful for cron / CI)
    failed = [r for r in all_results if not r["ok"]]
    if failed:
        logger.warning("%d check(s) failed", len(failed))
        sys.exit(2)
    else:
        logger.info("All %d check(s) passed", len(all_results))


if __name__ == "__main__":
    main()
