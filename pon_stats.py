"""Extract the two byte counters from a router statistics table."""

import re
from html.parser import HTMLParser


class StatTable(HTMLParser):
    def __init__(self):
        super().__init__()
        self.row = None
        self.cell = None
        self.rows = []
        self.ignore = False

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.ignore = True
        elif tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None and not self.ignore:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.ignore = False
        elif tag in ("td", "th") and self.row is not None and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = self.cell = None


def parse_stats(html):
    table = StatTable()
    table.feed(html)
    names = {"bytes received": "rx", "bytes sent": "tx"}
    result = {}
    for row in table.rows:
        for label, value in zip(row, row[1:]):
            key = names.get(label.rstrip(": ").lower())
            if key is None:
                continue
            if key in result or not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", value):
                raise ValueError("Ambiguous counter on statistics page")
            count = int(value.replace(",", ""))
            if count >= 2**64:
                raise ValueError("Counter exceeds unsigned 64-bit range")
            result[key] = count
    if result.keys() != {"rx", "tx"}:
        raise ValueError("PON byte counters missing")
    return result["rx"], result["tx"]
