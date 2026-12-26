"""Read HomeSec's published usage snapshot. All periods use UTC."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import math
import sqlite3
import time

UTC = timezone.utc
PUBLISHED = Path("/srv/homesec/bandwidth.sqlite")
STALE_MS = 150_000


def period_starts(now_ms):
    today = datetime.fromtimestamp(now_ms / 1000, UTC).date()
    return {"day": today, "week": today - timedelta(days=today.weekday()),
            "month": today.replace(day=1)}


def midnight_ms(day):
    return int(datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()) * 1000


def report(path=PUBLISHED, now_ms=None):
    now_ms = time.time_ns() // 1_000_000 if now_ms is None else now_ms
    starts = period_starts(now_ms)
    cards = {key: dict(value=None, unit="", note="Waiting for data",
                       down=None, up=None, coverage=None) for key in starts}
    try:
        with closing(sqlite3.connect(Path(path).absolute().as_uri() + "?mode=ro",
                                     uri=True, timeout=0.2)) as db:
            rows = db.execute(
                "SELECT day, down_bytes, up_bytes, full_ms, last_ms FROM daily "
                "WHERE day BETWEEN ? AND ? ORDER BY day",
                (min(starts.values()).isoformat(), starts["day"].isoformat())).fetchall()
        for key, start in starts.items():
            days = [r for r in rows if r[0] >= start.isoformat()]
            if not days:
                continue
            last = days[-1][4]
            if last > now_ms:
                raise ValueError("Snapshot is ahead of the reporting clock")
            down, up, full = (sum(r[i] for r in days) for i in (1, 2, 3))
            elapsed = max(1, now_ms - midnight_ms(start))
            if min(down, up, full) < 0 or full > elapsed or not math.isfinite(down + up):
                raise ValueError("Invalid usage snapshot")
            total = down + up
            unit, scale = ("GB", 1e9) if total >= 1e9 else ("MB", 1e6)
            value = "<0.01" if 0 < total < scale / 100 else f"{total / scale:.2f}"
            coverage = full / elapsed
            pct = math.floor(100 * coverage)
            status = "Stale · " if now_ms - last > STALE_MS else ""
            cards[key] = dict(value=value, unit=unit, down=down, up=up,
                              coverage=coverage, note=f"{status}Estimated · {pct}% covered")
    except (sqlite3.DatabaseError, ValueError, TypeError, OverflowError):
        return {key: dict(value=None, unit="", note="Data unavailable",
                          down=None, up=None, coverage=None) for key in starts}
    return cards
