"""Tiny builders for test events, so each test shows only the fields that matter."""

from itertools import count

_ids = count(1)


def _new_id() -> str:
    return f"evt-{next(_ids)}"


def heartbeat(timestamp, charger_id="CHG-1", event_id=None):
    return {
        "event_id": event_id or _new_id(),
        "type": "heartbeat",
        "charger_id": charger_id,
        "timestamp": timestamp,
    }


def _session_event(event_type, timestamp, meter_wh, session_id, charger_id, event_id):
    return {
        "event_id": event_id or _new_id(),
        "type": event_type,
        "charger_id": charger_id,
        "timestamp": timestamp,
        "session_id": session_id,
        "meter_wh": meter_wh,
    }


def start(timestamp, meter_wh, session_id="SES-1", charger_id="CHG-1", event_id=None):
    return _session_event("session_start", timestamp, meter_wh, session_id, charger_id, event_id)


def meter(timestamp, meter_wh, session_id="SES-1", charger_id="CHG-1", event_id=None):
    return _session_event("meter_value", timestamp, meter_wh, session_id, charger_id, event_id)


def stop(timestamp, meter_wh, session_id="SES-1", charger_id="CHG-1", event_id=None):
    return _session_event("session_stop", timestamp, meter_wh, session_id, charger_id, event_id)


def post_all(client, events):
    """POST each event and fail loudly if any of them isn't 2xx."""
    for event in events:
        response = client.post("/events", json=event)
        assert 200 <= response.status_code < 300, (event, response.json())
