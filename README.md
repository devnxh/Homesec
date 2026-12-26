# HomeSec

HomeSec is a home-network monitor built for a diskless Alpine Linux server. It keeps measurement history on USB and serves a read-only dashboard for questions like “Did latency rise at the gateway or only on the internet?” and “Which device appeared on the network?” This repository contains the dashboard, selected collectors and a local demo that works without router access.

![HomeSec overview showing bandwidth estimates, a download and upload chart, service status and three example devices](docs/dashboard.png)

*The running demo shows 48 synthetic speed tests and three example devices. The usage cards show the same 1.10 GB because the fixture contains a single day of data.*

## Server hardware

The HomeSec server boots Alpine Linux in diskless mode and keeps its monitoring history on USB.

| Component | Original deployment |
| --- | --- |
| Processor | Intel Core 2 Duo E7500 |
| Memory | 2 GB RAM |
| Boot and persistent storage | 16 GB USB flash drive, FAT32 |
| Operating system | Alpine Linux 3.25 with OpenRC |

## Run it locally

You need Git and Python 3.10 or newer. Clone the project and enter its directory.

```sh
git clone https://github.com/devnxh/Homesec.git
cd Homesec
```

**Linux or macOS**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python demo.py
```

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe demo.py
```

Open [the local dashboard](http://127.0.0.1:5000). Select **Internet** to compare gateway and internet latency, then **Devices** and filter by **Unknown** to find the example device missing from the trust list. Press Ctrl+C in the terminal to stop the demo.

The demo generates temporary SQLite databases and JSON files at startup. It runs independently of the collectors and uses example addresses throughout. Auto-refresh checks for fresh readings once a minute while the page is visible. Restart the demo to generate a fresh set after the sample snapshots expire.

## Dashboard views

| View | What to look for |
| --- | --- |
| Overview | Estimated usage today, this week and this month, the latest speed results, connectivity status and recently seen devices. |
| Internet | Download and upload speeds in Mbps, router and internet latency in milliseconds, and packet loss for both targets. Expand **Readings** under a chart to inspect individual samples. |
| Devices and Topology | Search the inventory by name, IP or MAC address. The map highlights devices seen in the past three minutes and identifies the configured gateway. Trust labels come from a local list. |
| AdGuard DNS | Query and blocked-query counts, filtering percentage, average processing time and protection status from AdGuard Home. |
| Security | The latest recorded scan per host, including observed TCP services and newly opened ports. Opening the view reads existing scan records. |
| System | CPU usage and temperature, memory, USB mount status, uptime and OpenRC service checks. |

## How data reaches the browser

Collectors write measurements to SQLite or publish JSON snapshots. Flask opens the databases in read-only mode and renders the dashboard with Jinja. Waitress listens on loopback. After the initial page load, the browser fetches updated content from the same endpoint and redraws the charts.

| Dashboard input | Contents |
| --- | --- |
| `homesec.db` | Device observations, security scan results, and the speed and latency history tables. The dashboard reads up to 120 speed rows and 576 latency rows. |
| `bandwidth.sqlite` | Daily download and upload estimates, milliseconds of complete coverage, and the last sample time. |
| `trusted.json` | Mapping from device MAC address to display name. Devices absent from the mapping appear as unknown. |
| `homesec-adguard.json`, `homesec-health.json`, `connectivity.json` | Timestamped snapshots for DNS, host health and connectivity. The dashboard accepts snapshots up to 180 seconds old. |

The temporary dataset is also a working example of the tables, timestamps and JSON fields a custom collector should supply. [Demo data generator](demo.py) · [Dashboard reader](dashboard.py)

## How HomeSec measures usage

**The overview estimates traffic from device rates.** The collector integrates download and upload rates between consecutive samples, using devices present in both. It skips intervals longer than ten seconds and breaks continuity across clock or router-session changes. It splits valid intervals at UTC midnight and retains up to 400 days of daily totals. The week starts on Monday.

**Coverage measures observation time.** An interval counts as fully covered when both samples contain the same device roster and include the configured server MAC. The percentage is fully covered time divided by elapsed time in the reporting period. Bytes from overlapping devices can still count during partial coverage. This explains the demo’s 1.10 GB alongside 0% coverage. [Collector](bandwidth_collect.py) · [Report calculation](bandwidth_report.py)

**Optical router counters provide a separate report.** On compatible routers, the PON collector reads cumulative byte counters once a minute and stores deltas in `pon-usage.sqlite`. A reset, excessive jump or long gap starts a new baseline. The report exposes day, month and all-time totals plus the number of omitted intervals. The overview cards use the device-rate database. [Counter sampler](usage_collect.py) · [Counter storage](usage_store.py) · [Report](usage_report.py)

## Use your own readings

Start with a directory containing the inputs above. Set `HOMESEC_DATA` to that directory, then start the dashboard using the same virtual environment as the demo. For example, on Alpine or another Linux host with snapshots under `/srv/homesec`, run this from the repository root.

```sh
HOMESEC_DATA=/srv/homesec .venv/bin/python dashboard.py
```

The server listens at the same loopback URL as the demo. The original Alpine layout keeps collector databases under `/media/usb/homesec` and publishes health and DNS snapshots under `/run`. Make those inputs available to the dashboard process with read access. `HOMESEC_DATA` selects the reader’s directory. Collector output paths are defined in their respective scripts.

| Collector or setting | Deployment requirement |
| --- | --- |
| [Speed](speed.py) and [latency](latency.py) | Schedule these one-shot scripts on the host. Speed sampling requires `speedtest-cli`. Latency sampling uses Linux `ping` and reads `HOMESEC_GATEWAY` for the router target. The topology view also uses this address. |
| [DNS](adguard_stats.py) and [health](health.py) | The DNS collector reads the loopback AdGuard Home control API using local credentials. Host health reads Linux `/proc`, hardware sensors and OpenRC service status. |
| Device-rate collector | Supply an adapter that calls `collect(fetch, unit, stop)` with the router’s roster and a known rate unit. Set `HOMESEC_SERVER_MAC` for coverage accounting. |
| Optical counter collector | Set `HOMESEC_ROUTER` to a compatible router that provides the expected PON statistics table. Collection requires the USB mount. |

Device discovery, scan ingestion and service scheduling come from the surrounding deployment. The public repository provides the reader and example records for those inputs. Keep your own credentials, device lists, databases, backups and recovery material outside the checkout.

## Tests and troubleshooting

Run the bandwidth tests from the repository root with Python 3.10 or newer.

```sh
python -m unittest -v test_bandwidth
```

The eight tests cover calendar boundaries, partial coverage, invalid samples, clock rollback, replay, concurrent writers, retention, backoff and shutdown flushing. They use temporary databases.

| Symptom | What to check |
| --- | --- |
| DNS or system health becomes unavailable in the demo | The sample snapshots have aged past three minutes. Restart `demo.py` for fresh timestamps. |
| Usage shows **Waiting for data** or **Data unavailable** | Check that `bandwidth.sqlite` is readable under `HOMESEC_DATA` and contains the `daily` table. An empty reporting period shows **Waiting for data**. |
| Topology shows **Gateway unassigned** | Match `HOMESEC_GATEWAY` to the IP of an observed device in `homesec.db`. |
