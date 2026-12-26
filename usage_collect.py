"""Read-only PON sampler. The router authenticates the server's browser session."""

import http.client
import os
import sqlite3
import sys
import time
from contextlib import closing

from pon_stats import parse_stats
from usage_report import DB
from usage_store import initialize, record

MOUNT = "/media/usb"
PAGE = "/admin/pon-stats.asp"
LIMIT = 128 * 1024


def sample():
    with closing(http.client.HTTPConnection(os.environ["HOMESEC_ROUTER"], timeout=8)) as conn:
        conn.request("GET", PAGE, headers={"Cache-Control": "no-cache", "Connection": "close"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("Statistics unavailable")
        data = response.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("Unexpected statistics page size")
    return parse_stats(data.decode("ascii", errors="replace"))


def collect():
    rx, tx = sample()
    if not os.path.ismount(MOUNT):
        raise OSError("USB volume unavailable")
    with closing(sqlite3.connect(DB, timeout=5)) as db:
        initialize(db)
        return record(db, int(time.time()), rx, tx, max_gap=125, max_bps=2_500_000_000)


def run():
    last_status = None
    while True:
        started = time.monotonic()
        try:
            status = collect()
        except (ValueError, http.client.HTTPException, OSError, sqlite3.Error) as exc:
            # Omit server-supplied response text and authentication details.
            status = "Collection unavailable: " + type(exc).__name__
        if status != last_status:
            print(status, flush=True)
            last_status = status
        time.sleep(max(1, 60 - (time.monotonic() - started)))


if __name__ == "__main__":
    if sys.argv[1:] == ["--read"]:
        rx, tx = sample()
        print(f"received={rx} sent={tx}")
    elif not sys.argv[1:]:
        run()
    else:
        raise SystemExit("Usage: usage_collect.py [--read]")
