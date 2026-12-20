"""GET /chargers/offline: the heartbeat rule and its edges."""

from factories import heartbeat, meter, post_all, start

AT = "2026-11-02T08:27:14Z"


def offline_at(client, at=AT):
    response = client.get("/chargers/offline", params={"at": at})
    assert response.status_code == 200
    return response.json()["offline"]


def test_charger_with_recent_heartbeat_is_online(client):
    post_all(client, [heartbeat("2026-11-02T08:26:54Z")])
    assert offline_at(client) == []


def test_heartbeat_exactly_300s_before_at_is_online(client):
    post_all(client, [heartbeat("2026-11-02T08:22:14Z")])
    assert offline_at(client) == []


def test_heartbeat_more_than_300s_before_at_is_offline(client):
    # 300.001 s: just over the limit.
    post_all(client, [heartbeat("2026-11-02T08:22:13.999Z")])
    assert offline_at(client) == ["CHG-1"]


def test_heartbeat_after_at_does_not_count(client):
    # The only recent heartbeat happens after `at`, so at `at` the latest
    # heartbeat is the old one.
    post_all(client, [heartbeat("2026-11-02T08:00:00Z"), heartbeat("2026-11-02T08:27:15Z")])
    assert offline_at(client) == ["CHG-1"]


def test_charger_known_only_from_session_events_is_offline(client):
    post_all(client, [start("2026-11-02T08:26:00Z", 100, charger_id="CHG-S")])
    assert offline_at(client) == ["CHG-S"]


def test_session_events_do_not_keep_a_charger_online(client):
    post_all(
        client,
        [
            heartbeat("2026-11-02T08:00:00Z"),  # stale
            start("2026-11-02T08:20:00Z", 100),
            meter("2026-11-02T08:27:00Z", 400),  # recent, but not a heartbeat
        ],
    )
    assert offline_at(client) == ["CHG-1"]


def test_charger_with_no_event_at_or_before_at_is_not_listed(client):
    # This charger's first event is after `at`, so it wasn't known yet.
    post_all(client, [start("2026-11-02T09:00:00Z", 100, charger_id="CHG-LATE")])
    assert offline_at(client) == []


def test_heartbeat_only_after_at_makes_charger_unknown_not_offline(client):
    post_all(client, [heartbeat("2026-11-02T08:30:00Z", charger_id="CHG-LATE")])
    assert offline_at(client) == []


def test_latest_heartbeat_is_by_timestamp_not_arrival_order(client):
    # The recent heartbeat arrives first, the old one later.
    post_all(client, [heartbeat("2026-11-02T08:27:00Z"), heartbeat("2026-11-02T07:00:00Z")])
    assert offline_at(client) == []


def test_duplicate_heartbeat_does_not_change_offline_answer(client):
    hb = heartbeat("2026-11-02T08:00:00Z")
    post_all(client, [hb])
    before = offline_at(client)
    post_all(client, [hb, hb])
    assert offline_at(client) == before == ["CHG-1"]


def test_offline_list_is_sorted(client):
    post_all(client, [start("2026-11-02T08:00:00Z", 0, session_id=f"S-{c}", charger_id=c) for c in ["CHG-9", "CHG-1", "CHG-5"]])
    assert offline_at(client) == ["CHG-1", "CHG-5", "CHG-9"]


def test_offline_requires_at(client):
    assert client.get("/chargers/offline").status_code == 400


def test_offline_rejects_invalid_at(client):
    assert client.get("/chargers/offline", params={"at": "not-a-time"}).status_code == 400


def test_at_with_url_encoded_ist_offset_is_accepted(client):
    post_all(client, [heartbeat("2026-11-02T08:26:54Z")])
    response = client.get("/chargers/offline?at=2026-11-02T13:57:14%2B05:30")
    assert response.status_code == 200
    assert response.json() == {"at": "2026-11-02T08:27:14Z", "offline": []}


def test_unencoded_plus_in_at_becomes_a_space_and_is_rejected(client):
    # Documented in the brief: an unencoded "+" arrives as a space.
    assert client.get("/chargers/offline?at=2026-11-02T13:57:14+05:30").status_code == 400
