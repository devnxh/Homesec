import json
import base64
import urllib.request
import urllib.error
import time
import os
from pathlib import Path

CONFIG = Path("/etc/homesec/adguard.json")
OUTPUT = Path("/run/homesec-adguard.json")
URL = "http://127.0.0.1:8080/control"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

opener = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    NoRedirect()
)

def api(endpoint):
    config = json.loads(CONFIG.read_text())

    credentials = (
        config["username"] + ":" +
        config["password"]
    )

    auth = base64.b64encode(
        credentials.encode()
    ).decode()

    request = urllib.request.Request(
        URL + endpoint,
        headers={"Authorization": "Basic " + auth}
    )

    with opener.open(request, timeout=5) as response:
        return json.load(response)

try:
    stats = api("/stats")
    status = api("/status")

    total = stats["num_dns_queries"]
    blocked = stats["num_blocked_filtering"]

    rate = round(
        blocked / total * 100, 2
    ) if total else 0

    data = {
        "available": True,
        "updated": time.time(),
        "running": status["running"],
        "protection": status["protection_enabled"],
        "queries": total,
        "blocked": blocked,
        "rate": rate,
        "processing_ms": round(
            stats["avg_processing_time"] * 1000, 2
        )
    }

except Exception as e:
    data = {
        "available": False,
        "updated": time.time(),
        "error": type(e).__name__
    }

temp = OUTPUT.with_suffix(".tmp")
temp.write_text(json.dumps(data))
temp.chmod(0o644)
os.replace(temp, OUTPUT)

print(json.dumps(data, indent=2))
