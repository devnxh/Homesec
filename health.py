import time
import json
import shutil
import subprocess
import urllib.request
import urllib.parse
from pathlib import Path

OUTPUT = Path("/run/homesec-health.json")
STATE = Path("/run/homesec-health-alerts.json")
USB = Path("/media/usb")
CONFIG = Path("/etc/homesec/telegram.json")

def cpu_sample():
    values = list(map(
        int,
        Path("/proc/stat").read_text()
        .splitlines()[0].split()[1:9]
    ))
    return sum(values), values[3] + values[4]

def cpu_usage():
    total1, idle1 = cpu_sample()
    time.sleep(1)
    total2, idle2 = cpu_sample()

    total = total2 - total1
    idle = idle2 - idle1

    if total <= 0:
        return None

    return round(
        max(0, min(100, 100 * (1 - idle / total))), 1
    )

def temperature():
    readings = []

    for hw in Path("/sys/class/hwmon").glob("hwmon*"):
        try:
            if (hw / "name").read_text().strip() != "coretemp":
                continue

            for sensor in hw.glob("temp*_input"):
                readings.append(
                    int(sensor.read_text()) / 1000
                )
        except (OSError, ValueError):
            continue

    return round(max(readings), 1) if readings else None

def service_status(name):
    try:
        return subprocess.run(
            ["rc-service", name, "status"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3
        ).returncode == 0
    except Exception:
        return False

def save_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data))
    temp.replace(path)

def notify(message):
    config = json.loads(CONFIG.read_text())

    url = (
        "https://api.telegram.org/bot"
        + config["token"] + "/sendMessage"
    )

    payload = urllib.parse.urlencode({
        "chat_id": config["chat_id"],
        "text": message
    }).encode()

    with urllib.request.urlopen(
        url, data=payload, timeout=10
    ) as response:
        if not json.load(response)["ok"]:
            raise RuntimeError("Telegram failed")

mem = {}

for line in Path("/proc/meminfo").read_text().splitlines():
    key, value = line.split(":", 1)
    mem[key] = int(value.split()[0])

ram = round(
    100 * (1 - mem["MemAvailable"] / mem["MemTotal"]), 1
)

mount = next((
    line.split()
    for line in Path("/proc/mounts").read_text().splitlines()
    if line.split()[1] == str(USB)
), None)

usb_status = "Not mounted"
storage = None

if mount:
    usb_status = (
        "Writable" if "rw" in mount[3].split(",")
        else "Read-only"
    )

    try:
        disk = shutil.disk_usage(USB)
        storage = round(100 * disk.used / disk.total, 1)
    except OSError:
        usb_status = "Storage error"

services = {
    name: service_status(name)
    for name in [
        "sshd",
        "crond",
        "adguardhome",
        "homesec-dashboard"
    ]
}

data = {
    "updated": time.time(),
    "cpu": cpu_usage(),
    "temperature": temperature(),
    "ram": ram,
    "ram_used_mb": (
        mem["MemTotal"] - mem["MemAvailable"]
    ) // 1024,
    "ram_total_mb": mem["MemTotal"] // 1024,
    "storage": storage,
    "usb_status": usb_status,
    "uptime": int(float(
        Path("/proc/uptime").read_text().split()[0]
    )),
    "services": services
}

save_json(OUTPUT, data)
print(json.dumps(data, indent=2))

issues = {}

if ram >= 90:
    issues["ram"] = "RAM usage above 90%"

if storage is not None and storage >= 90:
    issues["storage"] = "USB storage above 90%"

if usb_status != "Writable":
    issues["usb"] = "USB status: " + usb_status

if data["temperature"] is not None:
    if data["temperature"] >= 85:
        issues["temperature"] = "CPU temperature above 85 C"

for name, running in services.items():
    if not running:
        issues[name] = name + " is not running"

try:
    history = json.loads(STATE.read_text())
except Exception:
    history = {}

history = {
    key: history.get(key, {"count": 0, "sent": False})
    for key in issues
}

pending = []

for key, message in issues.items():
    history[key]["count"] += 1

    if history[key]["count"] >= 3:
        if not history[key]["sent"]:
            pending.append(key)

if pending:
    try:
        notify(
            "⚠️ HOMESEC SYSTEM HEALTH ALERT\n\n"
            + "\n".join(issues[k] for k in pending)
        )

        for key in pending:
            history[key]["sent"] = True

    except Exception:
        print("Health notification pending retry")

save_json(STATE, history)
