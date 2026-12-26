import os
from datetime import datetime, timezone

TYPES = {
    "phone": "📱",
    "computer": "💻",
    "tv": "📺",
    "router": "🌐",
    "server": "🖥️",
    "tablet": "📲",
    "other": "❔"
}

def build(devices):
    gateway = os.environ.get("HOMESEC_GATEWAY")
    router = None
    rows = []
    for device in devices:
        kind = "router" if device["ip"] == gateway else "other"
        try:
            seen = datetime.fromisoformat(device["last_seen"])
            recent = 0 <= (datetime.now(timezone.utc) - seen).total_seconds() <= 180
        except (TypeError, ValueError):
            recent = False
        row = dict(device, type=kind, icon=TYPES[kind], online=recent)
        if kind == "router":
            router = row
        else:
            rows.append(row)
    return {"router": router, "devices": rows}
