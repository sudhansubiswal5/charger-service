"""The core promise: the same events in any order give the same answers."""

import random

from fastapi.testclient import TestClient

from app import create_app
from factories import heartbeat, meter, start, stop

# A small mixed scenario: IST and UTC timestamps, milliseconds, a session
# whose start arrives late, an in-progress session and a missing start.
EVENTS = [
    heartbeat("2026-11-02T08:00:00Z", charger_id="CHG-1"),
    heartbeat("2026-11-02T13:35:00+05:30", charger_id="CHG-1"),  # 08:05Z
    heartbeat("2026-11-02T08:20:00.500Z", charger_id="CHG-2"),
    start("2026-11-02T08:01:00Z", 1000, session_id="S-1", charger_id="CHG-1"),
    meter("2026-11-02T08:03:00Z", 1800, session_id="S-1", charger_id="CHG-1"),
    stop("2026-11-02T13:36:00+05:30", 2600, session_id="S-1", charger_id="CHG-1"),
    start("2026-11-02T08:10:00Z", 50, session_id="S-2", charger_id="CHG-2"),
    meter("2026-11-02T08:12:00Z", 70, session_id="S-2", charger_id="CHG-2"),
    meter("2026-11-02T08:15:00Z", 95, session_id="S-2", charger_id="CHG-2"),
    stop("2026-11-02T08:30:00Z", 400, session_id="S-3", charger_id="CHG-3"),
]
QUERY_TIMES = ["2026-11-02T08:02:00Z", "2026-11-02T08:09:59Z", "2026-11-02T08:25:00.500Z", "2026-11-02T09:00:00Z"]


def snapshot(order):
    """Ingest events in the given order (each twice, as retries) and return every answer."""
    client = TestClient(create_app())
    for event in order:
        client.post("/events", json=event)
        client.post("/events", json=event)
    answers = {"sessions": client.get("/sessions").json()}
    for at in QUERY_TIMES:
        answers[f"offline@{at}"] = client.get("/chargers/offline", params={"at": at}).json()
        answers[f"chargers@{at}"] = client.get("/chargers", params={"at": at}).json()
    for sid in ["S-1", "S-2", "S-3", "S-404"]:
        response = client.get(f"/sessions/{sid}/energy")
        answers[f"energy@{sid}"] = (response.status_code, response.json())
    return answers


def test_answers_do_not_depend_on_arrival_order():
    expected = snapshot(EVENTS)
    assert snapshot(list(reversed(EVENTS))) == expected
    rng = random.Random(42)
    for _ in range(20):
        shuffled = EVENTS[:]
        rng.shuffle(shuffled)
        assert snapshot(shuffled) == expected


def test_scenario_answers_are_what_the_rules_say():
    answers = snapshot(EVENTS)
    assert answers["energy@S-1"] == (200, {"session_id": "S-1", "charger_id": "CHG-1", "energy_wh": 1600, "status": "completed"})
    assert answers["energy@S-2"] == (200, {"session_id": "S-2", "charger_id": "CHG-2", "energy_wh": 45, "status": "in_progress"})
    assert answers["energy@S-3"] == (409, {"error": "missing_start"})
    assert answers["energy@S-404"][0] == 404
    # 08:09:59Z: CHG-1's last heartbeat was 08:05 (online); CHG-2 only had a
    # session start at 08:10, so it isn't known yet.
    assert answers["offline@2026-11-02T08:09:59Z"]["offline"] == []
    # 08:25:00.5Z: CHG-1's last heartbeat 08:05 is 20 min old -> offline;
    # CHG-2's heartbeat at 08:20:00.5 is exactly 300 s old -> online.
    assert answers["offline@2026-11-02T08:25:00.500Z"]["offline"] == ["CHG-1"]
