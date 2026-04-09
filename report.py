"""
report.py — Static HTML status page generator for homelab-monitor.

Reads recent history from the SQLite database and writes a self-contained
index.html file. No web server required — open it directly in a browser
or serve it with any static file host.
"""

import datetime
import html
import sqlite3
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# HTML template
# ---------------------------------------------------------------------------

_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta http-equiv="refresh" content="300" />
  <title>Homelab Monitor</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: system-ui, -apple-system, sans-serif;
      background: #0f172a;
      color: #e2e8f0;
      padding: 2rem 1rem;
    }}
    h1 {{ font-size: 1.6rem; margin-bottom: 0.25rem; }}
    .subtitle {{ color: #94a3b8; font-size: 0.875rem; margin-bottom: 2rem; }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
      gap: 1rem;
    }}
    .card {{
      background: #1e293b;
      border-radius: 0.75rem;
      padding: 1rem 1.25rem;
      border-left: 4px solid #334155;
    }}
    .card.ok   {{ border-left-color: #22c55e; }}
    .card.down {{ border-left-color: #ef4444; }}
    .card.warn {{ border-left-color: #f59e0b; }}
    .card-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 0.5rem;
    }}
    .card-name {{ font-weight: 600; font-size: 1rem; }}
    .badge {{
      font-size: 0.7rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      padding: 0.2rem 0.55rem;
      border-radius: 999px;
    }}
    .badge.ok   {{ background: #166534; color: #86efac; }}
    .badge.down {{ background: #7f1d1d; color: #fca5a5; }}
    .badge.warn {{ background: #78350f; color: #fcd34d; }}
    .card-detail {{ font-size: 0.8rem; color: #94a3b8; margin-bottom: 0.6rem; }}
    .uptime-bar-wrap {{
      background: #334155;
      border-radius: 4px;
      height: 6px;
      overflow: hidden;
    }}
    .uptime-bar {{
      height: 100%;
      border-radius: 4px;
      background: #22c55e;
      transition: width 0.3s;
    }}
    .uptime-bar.warn  {{ background: #f59e0b; }}
    .uptime-bar.down  {{ background: #ef4444; }}
    .uptime-label {{
      font-size: 0.7rem;
      color: #64748b;
      margin-top: 0.3rem;
      text-align: right;
    }}
    .history-dots {{
      display: flex;
      gap: 2px;
      margin-top: 0.5rem;
    }}
    .dot {{
      flex: 1;
      height: 8px;
      border-radius: 2px;
      background: #334155;
    }}
    .dot.ok   {{ background: #22c55e; }}
    .dot.down {{ background: #ef4444; }}
    .footer {{
      margin-top: 2rem;
      font-size: 0.75rem;
      color: #475569;
      text-align: center;
    }}
  </style>
</head>
<body>
  <h1>🖥️ Homelab Monitor</h1>
  <p class="subtitle">Generated {generated_at} &mdash; auto-refreshes every 5 minutes</p>

  <div class="grid">
    {cards}
  </div>

  <p class="footer">homelab-monitor &bull; <a href="https://github.com/cbdonohue/homelab-monitor" style="color:#475569">GitHub</a></p>
</body>
</html>
"""

_CARD_TEMPLATE = """\
<div class="card {status_class}">
  <div class="card-header">
    <span class="card-name">{emoji} {name}</span>
    <span class="badge {status_class}">{status_text}</span>
  </div>
  <div class="card-detail">{detail}</div>
  <div class="uptime-bar-wrap">
    <div class="uptime-bar {uptime_class}" style="width:{uptime_pct:.1f}%"></div>
  </div>
  <div class="uptime-label">{uptime_pct:.1f}% uptime (last {window} checks)</div>
  <div class="history-dots">{dots}</div>
</div>"""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_report(db_path: str, output_path: str, history_window: int = 48) -> None:
    """
    Read the last *history_window* check results for each service from the
    SQLite database and write a static HTML status page to *output_path*.
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        services = _load_service_summary(conn, history_window)
    finally:
        conn.close()

    cards_html = "\n    ".join(_render_card(s, history_window) for s in services)
    generated_at = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC"
    )
    page = _HTML_TEMPLATE.format(
        generated_at=generated_at,
        cards=cards_html,
    )
    Path(output_path).write_text(page, encoding="utf-8")


def _load_service_summary(conn: sqlite3.Connection, window: int) -> list[dict]:
    """Return a list of service summaries with recent check history."""
    # Get distinct services
    rows = conn.execute(
        "SELECT DISTINCT service_name, check_type FROM checks ORDER BY service_name"
    ).fetchall()

    summaries = []
    for row in rows:
        name = row["service_name"]
        check_type = row["check_type"]

        # Latest result
        latest = conn.execute(
            """
            SELECT ok, detail, checked_at
            FROM checks
            WHERE service_name = ? AND check_type = ?
            ORDER BY checked_at DESC
            LIMIT 1
            """,
            (name, check_type),
        ).fetchone()

        # History window
        history = conn.execute(
            """
            SELECT ok FROM checks
            WHERE service_name = ? AND check_type = ?
            ORDER BY checked_at DESC
            LIMIT ?
            """,
            (name, check_type, window),
        ).fetchall()
        history_bools = [bool(h["ok"]) for h in history]

        ok_count = sum(history_bools)
        total_count = len(history_bools)
        uptime_pct = (ok_count / total_count * 100) if total_count > 0 else 0.0

        summaries.append(
            {
                "name": name,
                "check_type": check_type,
                "ok": bool(latest["ok"]) if latest else None,
                "detail": latest["detail"] if latest else "No data",
                "last_checked": latest["checked_at"] if latest else None,
                "history": history_bools,
                "uptime_pct": uptime_pct,
                "window": total_count,
            }
        )
    return summaries


def _render_card(service: dict, window: int) -> str:
    ok = service["ok"]
    if ok is None:
        status_class = "warn"
        status_text = "UNKNOWN"
    elif ok:
        status_class = "ok"
        status_text = "UP"
    else:
        status_class = "down"
        status_text = "DOWN"

    uptime_pct = service["uptime_pct"]
    if uptime_pct >= 99:
        uptime_class = ""
    elif uptime_pct >= 90:
        uptime_class = "warn"
    else:
        uptime_class = "down"

    emoji = {
        "http": "🌐", "https": "🌐", "port": "🔌",
        "ssl": "🔒", "ping": "📡", "docker": "🐳",
    }.get(service["check_type"].lower(), "🔧")

    # Render up-to-48 dots (oldest left, newest right)
    dots = list(reversed(service["history"]))  # history is newest-first
    dot_html = "".join(
        f'<div class="dot {("ok" if d else "down")}" title="{"OK" if d else "DOWN"}"></div>'
        for d in dots
    )
    # Pad to window if fewer checks exist
    pad = window - len(dots)
    dot_html = '<div class="dot"></div>' * pad + dot_html

    return _CARD_TEMPLATE.format(
        status_class=status_class,
        status_text=status_text,
        emoji=emoji,
        name=html.escape(service["name"]),
        detail=html.escape(service["detail"]),
        uptime_pct=uptime_pct,
        uptime_class=uptime_class,
        window=service["window"],
        dots=dot_html,
    )
