"""Serve the dashboard with generated observations in a temporary directory."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from bandwidth_collect import initialize


def populate(directory):
    now = datetime.now(timezone.utc)
    devices = [
        ("192.0.2.1", "02:00:00:00:00:01", "Example gateway"),
        ("192.0.2.2", "02:00:00:00:00:02", "Example server"),
        ("192.0.2.3", "02:00:00:00:00:03", None),
    ]
    with closing(sqlite3.connect(directory / "homesec.db")) as db, db:
        db.executescript("""
            CREATE TABLE devices(ip, mac, last_seen);
            CREATE TABLE speed_history(timestamp, download, upload);
            CREATE TABLE latency_history(timestamp, target, latency, packet_loss);
            CREATE TABLE security_scans(id INTEGER PRIMARY KEY, device, ip, timestamp, ports, new_ports);
        """)
        db.executemany("INSERT INTO devices VALUES (?,?,?)",
                       [(ip, mac, now.isoformat()) for ip, mac, _ in devices])
        for i in range(48):
            stamp = (now - timedelta(minutes=5 * (47 - i))).isoformat()
            wave = math.sin(i / 3)
            db.execute("INSERT INTO speed_history VALUES (?,?,?)",
                       (stamp, round(150 + 12 * wave, 2), round(48 - 4 * wave, 2)))
            for target, ms in [("Router", 1.5), ("Internet", 16)]:
                db.execute("INSERT INTO latency_history VALUES (?,?,?,?)",
                           (stamp, target, round(ms + wave, 2), 0))
        db.execute("INSERT INTO security_scans VALUES (1,?,?,?,?,?)",
                   ("Example server", devices[1][0], now.isoformat(),
                    json.dumps({"443": {"service": "HTTPS", "review": "Informational"}}), "[]"))
    timestamp = now.timestamp()
    with closing(sqlite3.connect(directory / "bandwidth.sqlite")) as db, db:
        initialize(db)
        db.execute("INSERT INTO daily VALUES (?,?,?,?,?)",
                   (now.date().isoformat(), 900_000_000, 200_000_000, 0, int(timestamp * 1000)))
    data = {
        "trusted.json": {mac: name for _, mac, name in devices if name},
        "homesec-adguard.json": dict(updated=timestamp, available=True, running=True,
                                    protection=True, queries=1000, blocked=73, rate=7.3, processing_ms=2),
        "homesec-health.json": dict(updated=timestamp, cpu=6, temperature=41, ram=25,
                                   ram_used_mb=512, ram_total_mb=2048, storage=15,
                                   usb_status="Writable", uptime=7200, services={"homesec-dashboard": True}),
        "connectivity.json": dict(updated=timestamp, status="Online"),
    }
    for name, value in data.items():
        (directory / name).write_text(json.dumps(value), encoding="utf-8")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        populate(Path(directory))
        os.environ["HOMESEC_DATA"] = directory
        os.environ["HOMESEC_GATEWAY"] = "192.0.2.1"
        from dashboard import app, serve

        print("HomeSec demo at http://127.0.0.1:5000", flush=True)
        serve(app, host="127.0.0.1", port=5000, threads=2)
