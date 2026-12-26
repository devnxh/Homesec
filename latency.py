import os
import subprocess
import sqlite3
import re
from datetime import datetime, timezone

DB = "/media/usb/homesec/homesec.db"

targets = {
    "Router": os.environ["HOMESEC_GATEWAY"],
    "Internet": "1.1.1.1"
}

with sqlite3.connect(DB, timeout=15) as db:
    db.execute("""
        CREATE TABLE IF NOT EXISTS latency_history (
            timestamp TEXT,
            target TEXT,
            latency REAL,
            packet_loss REAL
        )
    """)

print("===== HOMESEC LATENCY MONITOR =====")

for name, host in targets.items():
    try:
        result = subprocess.run(
            ["ping", "-c", "5", "-W", "3", host],
            capture_output=True,
            text=True,
            timeout=20
        )

        loss_match = re.search(
            r"([\d.]+)% packet loss",
            result.stdout
        )

        latency_match = re.search(
            r"min/avg/max[^=]*=\s*[\d.]+/([\d.]+)/",
            result.stdout
        )

        if not loss_match:
            print(f"[ERROR] {name}: No ping statistics")
            continue

        loss = float(loss_match.group(1))
        latency = float(latency_match.group(1)) \
            if latency_match else None

        now = datetime.now(timezone.utc).isoformat()

        with sqlite3.connect(DB, timeout=15) as db:
            db.execute(
                "INSERT INTO latency_history VALUES (?, ?, ?, ?)",
                (now, name, latency, loss)
            )

        print(f"[{name}] {host}")
        print(f"Latency: {latency} ms")
        print(f"Packet loss: {loss}%")

    except Exception as e:
        print(f"[ERROR] {name}: {e}")

print("===== MONITORING COMPLETE =====")
