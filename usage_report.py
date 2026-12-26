"""Read the separate, persistent usage database for the dashboard and bot."""

import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from usage_store import UTC, daily_history, summary

DB = Path("/media/usb/homesec/pon-usage.sqlite")


def format_bytes(value):
    if value is None:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if value < 1000 or unit == "PB":
            return f"{value:,} B" if unit == "B" else f"{value:,.2f} {unit}"
        value /= 1000


def report(path=Path("/srv/homesec/pon-usage.sqlite"), now=None):
    now = int(time.time()) if now is None else now
    today = datetime.fromtimestamp(now, UTC).date()
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.execute("BEGIN")
            totals = summary(db, now)
            rows = daily_history(db, (today - timedelta(days=29)).isoformat(), today.isoformat())
    except sqlite3.Error:
        return {"status": "Usage database unavailable", "periods": [], "history": []}
    last = totals["last_sample"]
    if last is None:
        status = "Waiting for first reading"
    else:
        when = datetime.fromtimestamp(last, UTC).strftime("%d %b %Y %H:%M:%S UTC")
        label = {"baseline": "Baseline recorded", "gap": "Gap in collection",
                 "reset_or_wrap": "Counter discontinuity", "implausible": "Unexpected counter jump",
                 "ok": "Tracking", "cross_midnight": "Tracking"}.get(totals["status"], "Unknown")
        if now - last > 180:
            label = "Collection stale"
        status = f"{label} · {when}"
    periods = [(label, format_bytes(rx), format_bytes(tx))
               for key, label in (("day", "Today"), ("month", "This month"), ("all_time", "All time"))
               for rx, tx in [totals[key]]]
    peak = max((max(rx, tx) for _, rx, tx in rows), default=0) or 1
    history = [(day, format_bytes(rx), format_bytes(tx), rx / peak * 100, tx / peak * 100)
               for day, rx, tx in reversed(rows)]
    return {"status": status, "periods": periods, "history": history, "omitted": totals["omitted"]}


def telegram_text():
    data = report()
    lines = ["Household internet usage (UTC)", data["status"]]
    lines.extend(f"{label} · ↓ {rx}  ↑ {tx}" for label, rx, tx in data["periods"])
    if data.get("omitted"):
        lines.append(f"Skipped intervals since tracking began: {data['omitted']}")
    return "\n".join(lines)
