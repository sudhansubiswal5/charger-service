"""Timezones: compare instants, never strings."""

from datetime import datetime, timezone

from events import format_timestamp, parse_timestamp
from factories import heartbeat, post_all


def test_z_and_ist_offset_are_the_same_instant():
    assert parse_timestamp("2026-11-02T08:26:54Z") == parse_timestamp("2026-11-02T13:56:54+05:30")


def test_milliseconds_are_parsed():
    parsed = parse_timestamp("2026-11-02T08:26:54.250Z")
    assert parsed == datetime(2026, 11, 2, 8, 26, 54, 250000, tzinfo=timezone.utc)


def test_any_number_of_fraction_digits_is_parsed():
    # Python 3.9's fromisoformat only takes 3 or 6 digits; we normalise.
    assert parse_timestamp("2026-11-02T08:26:54.5Z").microsecond == 500000
    assert parse_timestamp("2026-11-02T08:26:54.123456789Z").microsecond == 123456


def test_offset_without_colon_is_parsed():
    assert parse_timestamp("2026-11-02T13:56:54+0530") == parse_timestamp("2026-11-02T08:26:54Z")


def test_returned_timestamps_are_utc_with_z():
    assert format_timestamp(parse_timestamp("2026-11-02T13:56:54+05:30")) == "2026-11-02T08:26:54Z"
    assert format_timestamp(parse_timestamp("2026-11-02T08:26:54.250Z")) == "2026-11-02T08:26:54.250Z"


def test_ist_heartbeat_is_compared_as_an_instant_not_a_string(client):
    # 13:56:54+05:30 is 08:26:54Z: 20 s before `at`, so online.
    # A string comparison would see "13:56" > "08:27" and call it the future.
    post_all(client, [heartbeat("2026-11-02T13:56:54+05:30")])
    assert client.get("/chargers/offline", params={"at": "2026-11-02T08:27:14Z"}).json()["offline"] == []


def test_utc_heartbeat_with_ist_at_is_compared_as_an_instant(client):
    post_all(client, [heartbeat("2026-11-02T08:26:54Z")])
    response = client.get("/chargers/offline", params={"at": "2026-11-02T13:57:14+05:30"})
    assert response.json() == {"at": "2026-11-02T08:27:14Z", "offline": []}
