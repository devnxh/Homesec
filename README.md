# HomeSec

HomeSec is a USB-backed, diskless Alpine Linux server for monitoring a home network. Its dashboard brings together speed tests, latency, packet loss, device history, DNS filtering and host health. Open the topology view to see which devices were recently observed, or inspect a usage card to see how much of the reporting period the collector covered.

This public edition contains the monitoring dashboard and selected collectors from the server. The dashboard is read-only. Its local demo uses invented observations, documentation IP addresses and synthetic device identifiers.

## Run the demo

With Python 3.10 or newer and a virtual environment active, run these commands from the repository root.

```sh
python -m pip install -r requirements.txt
python demo.py
```

Open **http://127.0.0.1:5000**. The demo creates temporary SQLite tables and JSON snapshots at startup. After three minutes the health and DNS snapshots expire, just as they do when a collector stops reporting. Restart the demo for a fresh sample.

## How the server works

| Component | What it does |
| --- | --- |
| Dashboard and topology | Flask renders device inventory, recorded port changes and history charts. Waitress serves the page on loopback. The browser periodically fetches a fresh snapshot. |
| Speed and latency | Alpine collectors call `speedtest-cli` and `ping` and store timestamped measurements in SQLite on USB. Set `HOMESEC_GATEWAY` for the router latency target. |
| DNS and system health | The collectors read AdGuard Home statistics, Linux resource counters and OpenRC service status. They publish JSON snapshots using atomic file replacement. |
| Bandwidth estimates | The rate integrator accumulates bytes between valid samples, splits intervals at UTC midnight and records coverage. A source adapter supplies the rate unit and device roster. Set `HOMESEC_SERVER_MAC` to identify the server for coverage accounting. |
| Optical network counters | A separate collector reads byte counters from a compatible router's PON statistics page. It records resets, long gaps and implausible jumps separately from observed usage. Set `HOMESEC_ROUTER` for this collector. |

For a local monitoring installation, `python dashboard.py` reads snapshots from `HOMESEC_DATA` (default `/srv/homesec`). The collectors use the Alpine deployment's USB and runtime directories. Supply the dashboard directory with read-only views of the relevant files. The demo generator illustrates their schemas.

The original deployment also had private administration, notifications and recovery tools. The repository excludes live databases, trusted-device lists, account configuration, credentials, certificates, backups and the boot image.
