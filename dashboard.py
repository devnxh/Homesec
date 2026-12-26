from flask import Flask, render_template_string
from waitress import serve
from pathlib import Path
from datetime import datetime, timezone
import sqlite3
import json
import os
from contextlib import closing
import time

from bandwidth_report import report as bandwidth_report
from topology import build

app = Flask(__name__)

@app.template_filter("utc_time")
def utc_time(value):
    try:
        dt = datetime.fromisoformat(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%d %b, %I:%M %p")
    except (ValueError, TypeError):
        return value or "Not recorded"


BASE = Path(os.environ.get("HOMESEC_DATA", "/srv/homesec")).resolve()
DB = BASE / "homesec.db"

def query(sql):
    try:
        with closing(sqlite3.connect(
            DB.as_uri() + "?mode=ro",
            uri=True,
            timeout=5
        )) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute(sql)]
    except sqlite3.Error:
        return []


def snapshot(name):
    try:
        data = json.loads((BASE / name).read_text(encoding="utf-8"))
        if 0 <= time.time() - data["updated"] <= 180:
            return data
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return {}


def security_data():
    rows = query("""
        SELECT * FROM security_scans
        WHERE id IN (
            SELECT MAX(id)
            FROM security_scans
            GROUP BY ip
        )
        ORDER BY device
    """)

    for row in rows:
        row["ports"] = json.loads(row["ports"])
        row["new_ports"] = json.loads(row["new_ports"])

    return rows

@app.route("/")
def dashboard():
    try:
        trusted = json.loads((BASE / "trusted.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        trusted = {}

    devices = query(
        "SELECT * FROM devices ORDER BY last_seen DESC"
    )

    for device in devices:
        mac = device["mac"]
        device["name"] = trusted.get(mac, "Unknown")
        device["trusted"] = mac in trusted

    topo = build(devices)

    speed = query("""
        SELECT * FROM speed_history
        ORDER BY timestamp DESC LIMIT 1
    """)

    latency = query("""
        SELECT * FROM latency_history
        WHERE target = 'Internet'
        ORDER BY timestamp DESC LIMIT 1
    """)

    return render_template_string(
        Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8"),
        speed_history=query(
            "SELECT * FROM speed_history "
            "ORDER BY timestamp DESC LIMIT 120"
        )[::-1],
        latency_history=query(
            "SELECT * FROM latency_history "
            "ORDER BY timestamp DESC LIMIT 576"
        )[::-1],
        bandwidth=bandwidth_report(BASE / "bandwidth.sqlite"),
        adguard=snapshot("homesec-adguard.json"),
        health=snapshot("homesec-health.json"),
        security=security_data(),
        devices=devices,
        topology=topo,
        speed=speed[0] if speed else {},
        latency=latency[0] if latency else {},
        internet=snapshot("connectivity.json").get("status", "Not verified"),
        unknown=sum(not d["trusted"] for d in devices)
    )

if __name__ == "__main__":
    serve(app, host="127.0.0.1", port=5000, threads=2)
