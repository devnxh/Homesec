"""Store PON counter deltas and query observed usage in UTC."""

from datetime import datetime, timedelta, timezone

UTC = timezone.utc
MAX_COUNTER = 2**64 - 1


def utc_day(timestamp):
    return datetime.fromtimestamp(timestamp, UTC).date().isoformat()


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS pon_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            ts INTEGER NOT NULL, rx TEXT NOT NULL, tx TEXT NOT NULL,
            boot_id TEXT, status TEXT NOT NULL, omitted INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pon_period (
            period TEXT PRIMARY KEY,
            rx INTEGER NOT NULL, tx INTEGER NOT NULL
        );
    """)


def record(db, ts, rx, tx, *, max_gap, max_bps, boot_id=None):
    """Record a validated sample. Counter decreases invalidate both directions."""
    if any(type(n) is not int or not 0 <= n <= MAX_COUNTER for n in (rx, tx)):
        raise ValueError("PON counters must be unsigned 64-bit integers")
    if type(ts) is not int or ts < 0 or max_gap <= 0 or max_bps <= 0:
        raise ValueError("Invalid timestamp or sampling limits")
    utc_day(ts)  # Validate the time before updating the baseline.
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT ts,rx,tx,boot_id,omitted FROM pon_state WHERE id=1").fetchone()
        start = ts
        status = "baseline"
        omitted = 0
        down = up = day = month = None
        if previous:
            start, old_rx, old_tx, old_boot, omitted = previous
            if ts <= start:
                return "stale"
            elapsed = ts - start
            delta_rx, delta_tx = rx - int(old_rx), tx - int(old_tx)
            if elapsed > max_gap:
                status = "gap"
            elif (boot_id is not None and old_boot is not None and boot_id != old_boot
                  or min(delta_rx, delta_tx) < 0):
                status = "reset_or_wrap"
            elif max(delta_rx, delta_tx) * 8 > max_bps * elapsed:
                status = "implausible"
            else:
                # A midnight reading closes the preceding day's interval.
                start_day, last_day = utc_day(start), utc_day(ts - 1)
                day = start_day if start_day == last_day else None
                month = start_day[:7] if start_day[:7] == last_day[:7] else None
                down, up = delta_rx, delta_tx
                status = "ok" if day else "cross_midnight"
        if down is not None:
            db.executemany("INSERT INTO pon_period VALUES (?,?,?) "
                           "ON CONFLICT(period) DO UPDATE SET "
                           "rx=rx+excluded.rx, tx=tx+excluded.tx",
                           [(key, down, up) for key in ("all", month, day) if key])
        elif previous:
            omitted += 1
        db.execute("INSERT OR REPLACE INTO pon_state VALUES (1,?,?,?,?,?,?)",
                   (ts, str(rx), str(tx), boot_id, status, omitted))
    return status


def summary(db, now):
    day = utc_day(now)
    periods = {key: (rx, tx) for key, rx, tx in db.execute(
        "SELECT period,rx,tx FROM pon_period WHERE period IN (?,?,?)", (day, day[:7], "all"))}
    last = db.execute("SELECT ts,status,omitted FROM pon_state WHERE id=1").fetchone()
    return {"day": periods.get(day, (None, None)), "month": periods.get(day[:7], (None, None)),
            "all_time": periods.get("all", (None, None)), "last_sample": last[0] if last else None,
            "status": last[1] if last else None, "omitted": last[2] if last else 0}


def daily_history(db, first_day, last_day):
    return db.execute("SELECT period,rx,tx FROM pon_period "
                      "WHERE period BETWEEN ? AND ? AND length(period)=10 ORDER BY period",
                      (first_day, last_day)).fetchall()
