"""GET /sessions/{id}/energy: completed, in progress, missing start, unknown."""

from factories import meter, post_all, start, stop


def energy(client, session_id="SES-1"):
    return client.get(f"/sessions/{session_id}/energy")


def test_completed_session_energy_is_stop_minus_start(client):
    post_all(client, [start("2026-11-02T08:00:00Z", 1000), stop("2026-11-02T09:00:00Z", 14967)])
    response = energy(client)
    assert response.status_code == 200
    assert response.json() == {
        "session_id": "SES-1",
        "charger_id": "CHG-1",
        "energy_wh": 13967,
        "status": "completed",
    }


def test_in_progress_energy_uses_latest_meter_value_by_timestamp_not_arrival(client):
    # The latest reading arrives first; an older one arrives after it.
    post_all(
        client,
        [
            start("2026-11-02T08:00:00Z", 1000),
            meter("2026-11-02T08:30:00Z", 3000),
            meter("2026-11-02T08:10:00Z", 1500),
        ],
    )
    assert energy(client).json()["energy_wh"] == 2000
    assert energy(client).json()["status"] == "in_progress"


def test_in_progress_with_no_meter_values_is_zero(client):
    post_all(client, [start("2026-11-02T08:00:00Z", 1000)])
    assert energy(client).json() == {
        "session_id": "SES-1",
        "charger_id": "CHG-1",
        "energy_wh": 0,
        "status": "in_progress",
    }


def test_stop_arriving_before_start_is_accepted(client):
    response = client.post("/events", json=stop("2026-11-02T09:00:00Z", 5000))
    assert response.status_code == 201


def test_meter_value_arriving_before_start_is_accepted(client):
    response = client.post("/events", json=meter("2026-11-02T08:30:00Z", 3000))
    assert response.status_code == 201


def test_session_without_start_returns_409_missing_start(client):
    post_all(client, [meter("2026-11-02T08:30:00Z", 3000), stop("2026-11-02T09:00:00Z", 5000)])
    response = energy(client)
    assert response.status_code == 409
    assert response.json() == {"error": "missing_start"}


def test_missing_start_arriving_later_is_reflected_in_next_query(client):
    post_all(client, [stop("2026-11-02T09:00:00Z", 5000)])
    assert energy(client).status_code == 409

    post_all(client, [start("2026-11-02T08:00:00Z", 1000)])
    assert energy(client).json()["energy_wh"] == 4000
    assert energy(client).json()["status"] == "completed"


def test_unknown_session_returns_404(client):
    assert energy(client, "SES-NOPE").status_code == 404


def test_meter_values_do_not_change_a_completed_session(client):
    post_all(
        client,
        [
            start("2026-11-02T08:00:00Z", 1000),
            stop("2026-11-02T09:00:00Z", 5000),
            meter("2026-11-02T08:30:00Z", 3000),
        ],
    )
    assert energy(client).json()["energy_wh"] == 4000


def test_duplicate_stop_does_not_change_energy(client):
    the_stop = stop("2026-11-02T09:00:00Z", 5000)
    post_all(client, [start("2026-11-02T08:00:00Z", 1000), the_stop, the_stop, the_stop])
    assert energy(client).json()["energy_wh"] == 4000


def test_sessions_on_different_chargers_are_kept_apart(client):
    post_all(
        client,
        [
            start("2026-11-02T08:00:00Z", 1000, session_id="A", charger_id="CHG-1"),
            start("2026-11-02T08:00:00Z", 50, session_id="B", charger_id="CHG-2"),
            stop("2026-11-02T09:00:00Z", 2000, session_id="A", charger_id="CHG-1"),
        ],
    )
    assert energy(client, "A").json()["energy_wh"] == 1000
    assert energy(client, "B").json() == {"session_id": "B", "charger_id": "CHG-2", "energy_wh": 0, "status": "in_progress"}
