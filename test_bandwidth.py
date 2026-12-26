"""Offline fixtures only. Never open the production database in these tests."""
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from bandwidth_collect import Collector, RETENTION_DAYS, collect, initialize, parse_rates
from bandwidth_report import midnight_ms, report

HOMESEC = "02:00:00:00:00:03"
A = "02:00:00:00:00:01"
B = "02:00:00:00:00:02"
BOUNDARY = midnight_ms(date(2027, 2, 1))  # Monday, first of the month, midnight UTC.


def body(*rows):
    return json.dumps({"localhost": {}, "blackList": [], "onlineList": [
        dict(qosListMac=mac, qosListIP=ip, qosListDownSpeed=down, qosListUpSpeed=up)
        for mac, ip, down, up in rows]})


def home(down, up):
    return body((HOMESEC, "192.0.2.5", down, up))


class UsageTests(unittest.TestCase):
    def setUp(self):
        marker = patch("bandwidth_collect.HOMESEC", HOMESEC)
        marker.start()
        self.addCleanup(marker.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "usage.sqlite"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        initialize(self.db)
        self.c = Collector(self.db, "kB/s")  # Explicit synthetic calibration.

    def sample(self, secs, payload, epoch="boot1", tick=None):
        return self.c.sample(payload, BOUNDARY + secs*1000,
                             (secs if tick is None else tick)*1000, epoch)

    def test_split_linear_ramp_on_all_three_boundaries(self):
        self.sample(-5, home(0, 4))
        self.sample(5, home(20, 4))
        self.c.flush()
        first, second = self.db.execute("SELECT * FROM daily ORDER BY day").fetchall()
        self.assertEqual(first[1:4], (25000, 20000, 5000))
        self.assertEqual(second[1:4], (75000, 20000, 5000))
        for v in report(self.path, BOUNDARY+5000).values():
            self.assertEqual((v["down"],v["up"],v["coverage"]), (75000,20000,1))

    def test_missing_bad_and_timeouts_break_continuity(self):
        for invalid in ["<html>login</html>", "{}", "[]", '{"onlineList":[]}',
                        home(None, 2), home(True, 0), home(-1, 1), home("NaN",0),
                        body((A,"x",2,0),(A.upper(),"y",1,0))]:
            self.sample(0, home(3,2))
            self.assertFalse(self.sample(1, invalid))
            self.assertIsNone(self.c.previous)
        self.sample(5, home(3,2))
        self.c.gap()  # HTTP timeout.
        self.assertFalse(self.sample(10, home(3,2)))
        self.assertFalse(self.sample(50, home(3,2)))
        self.assertFalse(self.sample(55, home(3,2), "restarted"))
        self.assertFalse(self.sample(60, home(3,2), "restarted", tick=57))
        self.assertFalse(self.c.pending)
        self.assertTrue(self.sample(65, home(3,2), "restarted", tick=62))
        self.c.flush()
        self.assertEqual(report(self.path, BOUNDARY+65000)["day"]["down"], 15000)

    def test_roster_changes_and_partial_coverage(self):
        def roster(other, ip):
            return body((HOMESEC, "192.0.2.5", 1, 1), (other, ip, 2, 3))
        self.sample(0, roster(A,"192.0.2.1"))
        self.sample(5, roster(A.upper(),"192.0.2.2"))
        self.sample(10, roster(B,"192.0.2.2"))
        self.sample(15, body((A,"192.0.2.1",2,2)))  # no overlapping devices
        self.sample(20, body((A,"192.0.2.1",2,2)))  # server absent
        self.c.flush()
        card = report(self.path,BOUNDARY+20000)["day"]
        self.assertEqual((card["down"], card["up"], card["coverage"]), (30000,35000,.25))

    def test_duplicate_clock_rollback_replay_and_storage(self):
        for t in (0,5,5):
            self.sample(t, home(1,1))
        self.c.gap()
        for t in (0,3,6,11):
            self.sample(t, home(1,1))
        self.c.flush()
        self.c.flush()
        with closing(sqlite3.connect(self.path)) as reopened:
            other = Collector(reopened,"kB/s")
            for t in (0,5,11,12,17):
                other.sample(home(1,1),BOUNDARY+t*1000,t*1000)
            other.flush()
        self.assertEqual(report(self.path,BOUNDARY+17000)["day"]["down"],15000)

    def test_distinct_periods_and_retention(self):
        now = date(2027,3,18)  # Thursday, mid-month
        for days_ago in (RETENTION_DAYS+1,25,10,2,0):
            start = midnight_ms(now - timedelta(days=days_ago))
            self.c.sample(home(2,0),start,start)
            self.c.sample(home(2,0),start+5000,start+5000)
            self.c.flush()
        cards = report(self.path,midnight_ms(now)+5000)
        self.assertEqual([cards[k]["down"] for k in ("day","week","month")],[10000,20000,30000])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM daily").fetchone()[0],4)

    def test_unavailable_waiting_zero_stale_and_units(self):
        missing = self.path.with_name("missing")
        self.assertEqual(report(missing)["day"]["note"], "Data unavailable")
        self.assertFalse(missing.exists())
        self.assertEqual(report(self.path)["month"]["note"],"Waiting for data")
        self.sample(10,home(0,0))
        self.sample(15,home(0,0))
        self.c.flush()
        card = report(self.path, BOUNDARY+200000)["day"]
        self.assertEqual((card["value"],card["unit"]),("0.00","MB"))
        self.assertIn("Stale",card["note"])
        with self.assertRaises(ValueError):
            parse_rates(home(1,1),"unknown")
        self.assertEqual(parse_rates(home(1,1),"KiB/s")[HOMESEC], [1024,1024])
        self.assertEqual(parse_rates(home(8,8),"bit/s")[HOMESEC], [1,1])

    def test_competing_batches_roll_back(self):
        other = Collector(self.db,"kB/s")
        for t in (0,5):
            self.sample(t,home(2,2))
            other.sample(home(2,2),BOUNDARY+t*1000,t*1000)
        self.c.flush()
        with self.assertRaises(RuntimeError):
            other.flush()
        self.assertEqual(self.db.execute("SELECT down_bytes FROM daily").fetchone()[0],10000)

    def test_poll_backoff_minute_flush_and_shutdown(self):
        class Clock:
            def __init__(self):
                self.seconds = 0
                self.delays = []

            def wait(self, seconds):
                self.delays.append(seconds)
                self.seconds += seconds

            def is_set(self):
                return self.seconds >= 85

        clock = Clock()
        saved = []

        def fetch(timeout):
            self.assertEqual(timeout, 3)
            if clock.seconds == 5:
                raise TimeoutError()
            if clock.seconds == 15:
                return b"expired", None
            if clock.seconds == 65:
                saved.append(self.db.execute("SELECT full_ms FROM daily").fetchone()[0])
            return home(1, 2), "boot"

        with patch("bandwidth_collect.time.monotonic", lambda: clock.seconds), \
             patch("bandwidth_collect.time.monotonic_ns", lambda: int(clock.seconds*1e9)), \
             patch("bandwidth_collect.time.time_ns", lambda: int((BOUNDARY+clock.seconds*1000)*1000000)):
            collect(fetch, "kB/s", clock, self.path)
        self.assertEqual(clock.delays[:4], [5,10,20,5])
        self.assertEqual(saved, [25000])
        self.assertEqual(self.db.execute("SELECT full_ms FROM daily").fetchone()[0], 45000)


if __name__ == "__main__":
    unittest.main()
