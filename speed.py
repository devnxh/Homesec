import subprocess
import sqlite3
import json
from datetime import datetime, timezone

DB = "/media/usb/homesec/homesec.db"

try:
    result = subprocess.run(
        ["speedtest-cli", "--json"],
        capture_output=True,
        text=True,
        timeout=180,
        check=True
    )

    data = json.loads(result.stdout)

    download = round(data["download"] / 1000000, 2)
    upload = round(data["upload"] / 1000000, 2)
    ping = round(data["ping"], 2)
    now = datetime.now(timezone.utc).isoformat()

    with sqlite3.connect(DB) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS speed_history (
                timestamp TEXT,
                download REAL,
                upload REAL,
                ping REAL
            )
        """)

        db.execute(
            "INSERT INTO speed_history VALUES (?, ?, ?, ?)",
            (now, download, upload, ping)
        )

    print("===== HOMESEC SPEED TEST =====")
    print(f"Download: {download} Mbps")
    print(f"Upload: {upload} Mbps")
    print(f"Latency: {ping} ms")
    print("Results saved.")

except Exception as e:
    print("Speed test failed:", e)
    raise SystemExit(1)
