"""Replay charger_events.json against a RUNNING API and run the section 08 checks.

This is the same thing the reviewers will do with their hidden file, so it's
the last check before submitting. Standard library only.

Usage (API already running on :8000):
    python scripts/replay.py ../charger_events.json
    python scripts/replay.py ../charger_events.json --api http://localhost:9000 --times 2
"""

import argparse
import http.client
import json
import sys
import urllib.parse

AT = "2026-11-02T08:27:14Z"


class Api:
    """Minimal JSON client that reuses one keep-alive connection
    (9,000 requests over fresh connections would be much slower)."""

    def __init__(self, base_url: str):
        url = urllib.parse.urlsplit(base_url)
        self.host, self.port = url.hostname, url.port or 80
        self.conn = http.client.HTTPConnection(self.host, self.port, timeout=10)

    def request(self, method, path, body=None):
        payload = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if payload else {}
        for attempt in range(2):  # reconnect once if the server closed the socket
            try:
                self.conn.request(method, path, body=payload, headers=headers)
                response = self.conn.getresponse()
                data = response.read()
                return response.status, json.loads(data) if data else None
            except (http.client.HTTPException, ConnectionError):
                self.conn.close()
                self.conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
                if attempt:
                    raise

    def get(self, path, **params):
        query = ("?" + urllib.parse.urlencode(params)) if params else ""  # encodes "+" as %2B
        return self.request("GET", path + query)


def replay(api, events):
    counts = {"2xx": 0, "400": 0, "other": 0}
    for event in events:
        status, _ = api.request("POST", "/events", event)
        key = "2xx" if 200 <= status < 300 else "400" if status == 400 else "other"
        counts[key] += 1
    return counts


def snapshot(api):
    return {
        "offline": api.get("/chargers/offline", at=AT),
        "SES-190FA3": api.get("/sessions/SES-190FA3/energy"),
        "SES-BF402D": api.get("/sessions/SES-BF402D/energy"),
        "chargers": api.get("/chargers", at=AT),
        "sessions": api.get("/sessions"),
    }


def check(label, ok, got):
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + ("" if ok else f"  (got {got})"))
    return ok


def run_checks(counts, snap):
    _, offline = snap["offline"]
    _, s1 = snap["SES-190FA3"]
    _, s2 = snap["SES-BF402D"]
    _, chargers = snap["chargers"]
    _, sessions = snap["sessions"]
    offline_ids = [c["charger_id"] for c in chargers.get("chargers", []) if c["status"] == "offline"]
    results = [
        check("9,091 accepted, 3 rejected", counts == {"2xx": 9091, "400": 3, "other": 0}, counts),
        check('offline at 08:27:14Z == ["CHG-591"]', offline.get("offline") == ["CHG-591"], offline),
        check("SES-190FA3 = 13967, completed", (s1.get("energy_wh"), s1.get("status")) == (13967, "completed"), s1),
        check("SES-BF402D = 6638, in_progress", (s2.get("energy_wh"), s2.get("status")) == (6638, "in_progress"), s2),
        check("30 chargers, only CHG-591 offline", len(chargers.get("chargers", [])) == 30 and offline_ids == ["CHG-591"], offline_ids),
        check("92 sessions", len(sessions.get("sessions", [])) == 92, len(sessions.get("sessions", []))),
    ]
    return all(results)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", nargs="?", default="../charger_events.json")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--times", type=int, default=2, help="how many times to post the whole file (default 2)")
    args = parser.parse_args()

    with open(args.file) as fh:
        events = json.load(fh)
    api = Api(args.api)
    print(f"Replaying {len(events)} events to {args.api}, {args.times}x")

    all_ok, first = True, None
    for round_no in range(1, args.times + 1):
        counts = replay(api, events)
        snap = snapshot(api)
        print(f"Round {round_no}: {counts}")
        all_ok &= run_checks(counts, snap)
        if first is None:
            first = snap
        else:
            all_ok &= check("every answer identical to round 1", snap == first, "answers changed")

    print("ALL CHECKS PASSED" if all_ok else "SOME CHECKS FAILED")
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
