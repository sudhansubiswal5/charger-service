"""POST /events: what gets accepted, what gets rejected, and duplicates."""

import pytest

from factories import heartbeat, meter, post_all, start, stop

T0 = "2026-11-02T08:00:00Z"


# --- Accepting valid events -------------------------------------------------


@pytest.mark.parametrize(
    "event",
    [heartbeat(T0), start(T0, 100), meter(T0, 150), stop(T0, 200)],
    ids=["heartbeat", "session_start", "meter_value", "session_stop"],
)
def test_valid_event_of_each_type_is_accepted(client, event):
    response = client.post("/events", json=event)
    assert response.status_code == 201
    assert response.json()["status"] == "accepted"


def test_first_event_can_be_a_session_event_with_no_heartbeat_before_it(client):
    response = client.post("/events", json=meter(T0, 500, charger_id="CHG-NEW"))
    assert response.status_code == 201


# --- Duplicates ---------------------------------------------------------------


def test_duplicate_event_returns_2xx(client):
    event = heartbeat(T0)
    assert client.post("/events", json=event).status_code == 201
    response = client.post("/events", json=event)
    assert response.status_code == 200
    assert response.json()["status"] == "duplicate"


def test_duplicate_does_not_change_energy(client):
    events = [start(T0, 1000), meter("2026-11-02T08:10:00Z", 1500), stop("2026-11-02T08:20:00Z", 2000)]
    post_all(client, events)
    before = client.get("/sessions/SES-1/energy").json()

    post_all(client, events)  # every event retried
    assert client.get("/sessions/SES-1/energy").json() == before


def test_retry_with_same_event_id_keeps_the_first_version(client):
    # Same event_id = same event. Even if a retry's body differed, the
    # first copy stays the truth.
    post_all(client, [start(T0, 1000, event_id="E1"), stop("2026-11-02T08:20:00Z", 2000)])
    client.post("/events", json=start(T0, 1500, event_id="E1"))
    assert client.get("/sessions/SES-1/energy").json()["energy_wh"] == 1000


# --- Malformed events -> 400, nothing stored ---------------------------------

HEARTBEAT_FIELDS = ["event_id", "type", "charger_id", "timestamp"]
SESSION_FIELDS = HEARTBEAT_FIELDS + ["session_id", "meter_wh"]
CASES = (
    [("heartbeat", heartbeat(T0), f) for f in HEARTBEAT_FIELDS]
    + [("session_start", start(T0, 100), f) for f in SESSION_FIELDS]
    + [("meter_value", meter(T0, 100), f) for f in SESSION_FIELDS]
    + [("session_stop", stop(T0, 100), f) for f in SESSION_FIELDS]
)


@pytest.mark.parametrize("kind,event,missing", CASES, ids=[f"{k}-without-{f}" for k, _, f in CASES])
def test_event_missing_a_required_field_is_rejected_with_400(client, kind, event, missing):
    broken = {k: v for k, v in event.items() if k != missing}
    assert client.post("/events", json=broken).status_code == 400


@pytest.mark.parametrize("bad_value", [None, ""])
def test_null_or_empty_required_field_counts_as_missing(client, bad_value):
    event = meter(T0, 100)
    event["session_id"] = bad_value
    assert client.post("/events", json=event).status_code == 400


@pytest.mark.parametrize("bad", ["yesterday", "2026-13-40T99:00:00Z", 1730534400])
def test_unparseable_timestamp_is_rejected(client, bad):
    assert client.post("/events", json=heartbeat(bad)).status_code == 400


def test_timestamp_without_utc_offset_is_rejected(client):
    # "08:00:00" with no offset could be any of 24 instants.
    assert client.post("/events", json=heartbeat("2026-11-02T08:00:00")).status_code == 400


def test_rejected_event_stores_nothing(client):
    broken = stop(T0, 2000, event_id="E-BAD", session_id="SES-X")
    del broken["meter_wh"]
    assert client.post("/events", json=broken).status_code == 400

    # The session doesn't exist...
    assert client.get("/sessions/SES-X/energy").status_code == 404
    # ...and the event_id wasn't "used up": a fixed copy is a new event.
    fixed = stop(T0, 2000, event_id="E-BAD", session_id="SES-X")
    assert client.post("/events", json=fixed).status_code == 201


def test_rejected_event_does_not_onboard_a_charger(client):
    broken = heartbeat(T0, charger_id="CHG-GHOST")
    del broken["event_id"]
    client.post("/events", json=broken)
    assert client.get("/chargers/offline", params={"at": T0}).json()["offline"] == []


def test_body_that_is_not_json_is_rejected(client):
    response = client.post("/events", content=b"not json", headers={"content-type": "application/json"})
    assert response.status_code == 400


def test_body_that_is_not_an_object_is_rejected(client):
    assert client.post("/events", json="heartbeat").status_code == 400


# --- Other event types --------------------------------------------------------


def test_other_event_type_is_accepted_and_ignored(client):
    event = {"event_id": "E9", "type": "status_notification", "charger_id": "CHG-9", "timestamp": T0}
    response = client.post("/events", json=event)
    assert response.status_code == 200
    assert response.json()["status"] == "ignored"


def test_other_event_type_with_no_fields_at_all_is_accepted(client):
    # Other types have no required fields, so even a bare one is fine.
    assert client.post("/events", json={"type": "firmware_status"}).status_code == 200


def test_other_event_type_does_not_onboard_a_charger(client):
    event = {"event_id": "E9", "type": "status_notification", "charger_id": "CHG-9", "timestamp": T0}
    client.post("/events", json=event)
    assert client.get("/chargers/offline", params={"at": T0}).json()["offline"] == []
    assert client.get("/chargers", params={"at": T0}).json()["chargers"] == []


# --- Bonus: arrays ------------------------------------------------------------


def test_array_body_ingests_each_event_independently(client):
    good = heartbeat(T0)
    bad = heartbeat(T0)
    del bad["charger_id"]
    other = {"type": "status_notification"}

    response = client.post("/events", json=[good, good, bad, other])
    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] == 1
    assert body["duplicates"] == 1
    assert body["ignored"] == 1
    assert [r["index"] for r in body["rejected"]] == [2]
