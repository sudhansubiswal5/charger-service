"""Section 08 checks against the real charger_events.json from the brief.

The data file is confidential, so it's not committed. Drop it into the
project root (or backend/, or point CHARGER_EVENTS at it) and these run;
otherwise they're skipped.
"""

import json
import os
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import create_app

BACKEND = Path(__file__).resolve().parent.parent
CANDIDATES = [os.environ.get("CHARGER_EVENTS"), BACKEND.parent / "charger_events.json", BACKEND / "charger_events.json"]
DATA_FILE = next((Path(p) for p in CANDIDATES if p and Path(p).is_file()), None)

pytestmark = pytest.mark.skipif(DATA_FILE is None, reason="charger_events.json not found")

AT = "2026-11-02T08:27:14Z"


@pytest.fixture(scope="module")
def events():
    return json.loads(DATA_FILE.read_text())


def replay(client, events):
    """POST every event in file order; return (accepted, rejected) counts."""
    accepted = rejected = 0
    for event in events:
        status = client.post("/events", json=event).status_code
        if 200 <= status < 300:
            accepted += 1
        elif status == 400:
            rejected += 1
        else:
            pytest.fail(f"unexpected status {status} for {event}")
    return accepted, rejected


def answers(client):
    return {
        "offline": client.get("/chargers/offline", params={"at": AT}).json(),
        "SES-190FA3": client.get("/sessions/SES-190FA3/energy").json(),
        "SES-BF402D": client.get("/sessions/SES-BF402D/energy").json(),
        "chargers": client.get("/chargers", params={"at": AT}).json(),
        "sessions": client.get("/sessions").json(),
    }


def check_section_08(result):
    assert result["offline"]["offline"] == ["CHG-591"]
    assert result["SES-190FA3"]["energy_wh"] == 13967
    assert result["SES-190FA3"]["status"] == "completed"
    assert result["SES-BF402D"]["energy_wh"] == 6638
    assert result["SES-BF402D"]["status"] == "in_progress"
    chargers = result["chargers"]["chargers"]
    assert len(chargers) == 30
    assert [c["charger_id"] for c in chargers if c["status"] == "offline"] == ["CHG-591"]
    assert len(result["sessions"]["sessions"]) == 92


def test_sample_file_passes_section_08_checks_and_replay_changes_nothing(events):
    client = TestClient(create_app())
    assert replay(client, events) == (9091, 3)
    first = answers(client)
    check_section_08(first)

    # POST the whole file a second time: every answer stays exactly the same.
    assert replay(client, events) == (9091, 3)
    assert answers(client) == first


def test_sample_file_in_shuffled_order_gives_the_same_answers(events):
    in_order = TestClient(create_app())
    replay(in_order, events)

    shuffled = events[:]
    random.Random(7).shuffle(shuffled)
    out_of_order = TestClient(create_app())
    replay(out_of_order, shuffled)

    assert answers(out_of_order) == answers(in_order)
