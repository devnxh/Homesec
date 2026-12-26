"""Usage integrator. A verified authenticated source must supply samples and units."""
import os
from contextlib import closing
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
import re
import sqlite3
import time

from bandwidth_report import UTC, midnight_ms

DATABASE = Path("/media/usb/homesec/bandwidth.sqlite")
HOMESEC = os.environ.get("HOMESEC_SERVER_MAC", "").lower()
UNITS = {"B/s": 1, "kB/s": 1000, "KiB/s": 1024, "bit/s": 0.125,
         "kbit/s": 125, "Mbit/s": 125000, "MB/s": 1000000}
MAC = re.compile(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}")
MAX_INTERVAL_MS = 10_000
RETENTION_DAYS = 400


def parse_rates(payload, unit):
    """Parse a complete roster. Units must be specified by the source adapter."""
    if unit not in UNITS or len(payload) > 262144:
        raise ValueError("Invalid unit or response length")
    doc = json.loads(payload)
    rows = doc.get("onlineList") if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= 254:
        raise ValueError("Invalid device roster")
    rates = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid device")
        mac = row.get("qosListMac")
        if not isinstance(mac, str) or not MAC.fullmatch(mac) or mac.lower() in rates:
            raise ValueError("Missing, invalid or duplicate MAC")
        pair = []
        for name in ("qosListDownSpeed", "qosListUpSpeed"):
            raw = row.get(name)
            if not isinstance(raw, (int, float, str)) or isinstance(raw, bool):
                raise ValueError("Missing rate")
            rate = float(raw) * UNITS[unit]
            if not math.isfinite(rate) or not 0 <= rate <= 1e9:
                raise ValueError("Invalid rate")
            pair.append(rate)
        rates[mac.lower()] = pair
    return rates


def initialize(db):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS daily (
                   day TEXT PRIMARY KEY, down_bytes REAL NOT NULL, up_bytes REAL NOT NULL,
                   full_ms INTEGER NOT NULL, last_ms INTEGER NOT NULL) WITHOUT ROWID""")


class Collector:
    """One in-memory minute, backed by an atomic transaction and durable watermark."""

    def __init__(self, db, unit):
        if unit not in UNITS:
            raise ValueError("Specify a calibrated rate unit")
        self.db = db
        self.unit = unit
        self.committed = self.watermark()
        self.latest = self.committed
        self.previous = None
        self.pending = {}

    def watermark(self):
        return self.db.execute("SELECT COALESCE(MAX(last_ms), 0) FROM daily").fetchone()[0]

    def gap(self):
        self.previous = None

    def sample(self, payload, wall_ms, mono_ms, epoch=None):
        # An adapter can use router boot/session identity to break continuity.
        try:
            rates = parse_rates(payload, self.unit)
        except (ValueError, TypeError, OverflowError, RecursionError):
            self.gap()
            return False
        if wall_ms < self.latest:
            self.gap()
            return False
        if wall_ms == self.latest:
            return False
        self.latest = wall_ms
        prev = self.previous
        self.previous = (wall_ms, mono_ms, rates, epoch)
        if not prev:
            return False
        start, mono_start, old, old_epoch = prev
        dt = wall_ms - start
        elapsed = mono_ms - mono_start
        if (epoch != old_epoch or not 0 < elapsed <= MAX_INTERVAL_MS or
                dt > MAX_INTERVAL_MS or abs(dt - elapsed) > 250):
            return False
        common = old.keys() & rates.keys()
        if not common:
            return False
        full = old.keys() == rates.keys() and HOMESEC in common
        ends = [(sum(old[m][i] for m in common), sum(rates[m][i] for m in common))
                for i in (0, 1)]
        left = start
        while left < wall_ms:
            day = datetime.fromtimestamp(left / 1000, UTC).date()
            right = min(wall_ms, midnight_ms(day + timedelta(days=1)))
            bucket = self.pending.setdefault(day.isoformat(), [0., 0., 0, 0])
            fraction = ((left - start) + (right - start)) / (2 * dt)
            for i, (before, after) in enumerate(ends):
                bucket[i] += (before + (after - before) * fraction) * (right-left) / 1000
            if full:
                bucket[2] += right - left
            bucket[3] = right
            left = right
        return True

    def flush(self):
        if not self.pending:
            return
        high = max(row[3] for row in self.pending.values())
        oldest = datetime.fromtimestamp(high / 1000, UTC).date() - timedelta(days=RETENTION_DAYS-1)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.watermark() != self.committed:
                raise RuntimeError("Another writer advanced the database")
            self.db.executemany("""INSERT INTO daily VALUES (?,?,?,?,?)
                ON CONFLICT(day) DO UPDATE SET down_bytes=down_bytes+excluded.down_bytes,
                up_bytes=up_bytes+excluded.up_bytes, full_ms=full_ms+excluded.full_ms,
                last_ms=excluded.last_ms""", [(day, *row) for day,row in self.pending.items()])
            self.db.execute("DELETE FROM daily WHERE day < ?", (oldest.isoformat(),))
        self.pending.clear()
        self.committed = high


def collect(fetch, unit, stop, path=DATABASE):
    """Future adapter contract: fetch(timeout) returns (body, router epoch).
    It must handle supported sign-in/renewal, enforce response limits, reject
    incomplete reads, and signal discontinuities including reauthentication.
    stop is an Event set by the service on shutdown.
    """
    if path == DATABASE and not Path("/media/usb").is_mount():
        raise RuntimeError("USB unavailable")
    with closing(sqlite3.connect(path, timeout=2)) as db:
        initialize(db)
        collector = Collector(db, unit)
        deadline = time.monotonic() + 60
        failures = 0
        try:
            while not stop.is_set():
                began = time.monotonic()
                try:
                    body, epoch = fetch(3)
                    rates_ok = collector.sample(body, time.time_ns()//1_000_000,
                                                time.monotonic_ns()//1_000_000, epoch)
                    failures = 0 if rates_ok or collector.previous else min(5, failures+1)
                except (OSError, ValueError, EOFError):
                    collector.gap()
                    failures = min(5, failures+1)
                now = time.monotonic()
                if now >= deadline:
                    collector.flush()
                    deadline = now + 60
                stop.wait(max(0, began + min(60, 5 * 2**failures) - now))
        finally:
            collector.flush()
