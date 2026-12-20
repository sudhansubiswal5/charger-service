"""Endpoints 4 and 5 (GET /chargers, GET /sessions), which feed the frontend."""

from factories import heartbeat, meter, post_all, start, stop

AT = "2026-11-02T08:27:14Z"


def test_chargers_lists_status_last_heartbeat_and_first_seen(client):
    post_all(
        client,
        [
            heartbeat("2026-11-02T06:00:20Z", charger_id="CHG-335"),
            heartbeat("2026-11-02T08:26:54Z", charger_id="CHG-335"),
            start("2026-11-02T07:00:00Z", 0, charger_id="CHG-591"),
        ],
    )
    response = client.get("/chargers", params={"at": AT})
    assert response.status_code == 200
    assert response.json() == {
        "at": AT,
        "chargers": [
            {"charger_id": "CHG-335", "status": "online", "last_heartbeat": "2026-11-02T08:26:54Z", "first_seen": "2026-11-02T06:00:20Z"},
            {"charger_id": "CHG-591", "status": "offline", "last_heartbeat": None, "first_seen": "2026-11-02T07:00:00Z"},
        ],
    }


def test_chargers_first_seen_is_earliest_event_even_if_it_arrived_last(client):
    post_all(client, [heartbeat("2026-11-02T08:00:00Z"), meter("2026-11-02T06:00:00Z", 10)])
    row = client.get("/chargers", params={"at": AT}).json()["chargers"][0]
    assert row["first_seen"] == "2026-11-02T06:00:00Z"


def test_chargers_last_heartbeat_ignores_heartbeats_after_at(client):
    post_all(client, [heartbeat("2026-11-02T08:00:00Z"), heartbeat("2026-11-02T09:00:00Z")])
    row = client.get("/chargers", params={"at": AT}).json()["chargers"][0]
    assert row["last_heartbeat"] == "2026-11-02T08:00:00Z"
    assert row["status"] == "offline"


def test_chargers_defaults_at_to_latest_event_timestamp(client):
    # Latest event is CHG-2's start at 13:40+05:30 = 08:10Z. CHG-1's heartbeat
    # at 08:06Z is 240 s before that, so CHG-1 is online at the default `at`.
    post_all(client, [heartbeat("2026-11-02T08:06:00Z"), start("2026-11-02T13:40:00+05:30", 0, charger_id="CHG-2")])
    body = client.get("/chargers").json()
    assert body["at"] == "2026-11-02T08:10:00Z"
    assert [c["status"] for c in body["chargers"]] == ["online", "offline"]


def test_chargers_skips_chargers_not_seen_by_at_and_is_sorted(client):
    post_all(
        client,
        [
            heartbeat("2026-11-02T08:00:00Z", charger_id="CHG-B"),
            heartbeat("2026-11-02T08:00:00Z", charger_id="CHG-A"),
            heartbeat("2026-11-02T09:00:00Z", charger_id="CHG-LATER"),
        ],
    )
    ids = [c["charger_id"] for c in client.get("/chargers", params={"at": AT}).json()["chargers"]]
    assert ids == ["CHG-A", "CHG-B"]


def test_chargers_on_empty_store_returns_empty_list(client):
    assert client.get("/chargers").json() == {"at": None, "chargers": []}


def test_chargers_rejects_invalid_at(client):
    assert client.get("/chargers", params={"at": "nope"}).status_code == 400


def test_sessions_lists_every_session_sorted_with_status_and_energy(client):
    post_all(
        client,
        [
            start("2026-11-02T08:00:00Z", 100, session_id="SES-C"),
            meter("2026-11-02T08:10:00Z", 600, session_id="SES-C"),
            stop("2026-11-02T08:30:00Z", 900, session_id="SES-B", charger_id="CHG-2"),
            start("2026-11-02T08:00:00Z", 0, session_id="SES-A"),
            stop("2026-11-02T08:40:00Z", 7000, session_id="SES-A"),
        ],
    )
    assert client.get("/sessions").json() == {
        "sessions": [
            {"session_id": "SES-A", "charger_id": "CHG-1", "status": "completed", "energy_wh": 7000},
            {"session_id": "SES-B", "charger_id": "CHG-2", "status": "missing_start", "energy_wh": None},
            {"session_id": "SES-C", "charger_id": "CHG-1", "status": "in_progress", "energy_wh": 500},
        ]
    }


def test_sessions_agrees_with_energy_endpoint(client):
    post_all(client, [start("2026-11-02T08:00:00Z", 100), meter("2026-11-02T08:10:00Z", 450)])
    listed = client.get("/sessions").json()["sessions"][0]
    single = client.get("/sessions/SES-1/energy").json()
    assert listed == single


def test_api_sends_cors_headers_for_the_frontend(client):
    response = client.get("/sessions", headers={"Origin": "http://localhost:3000"})
    assert response.headers.get("access-control-allow-origin") == "*"
