"""HTTP layer: routes, status codes and JSON shapes.

This file only translates between HTTP and the store. All the rules live in
events.py (what's valid) and store.py (what the answers are), so the
contract here stays easy to compare against the brief line by line.
"""

from typing import Any, Optional, Tuple

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from events import InvalidEvent, format_timestamp, parse_event, parse_timestamp
from store import MISSING_START, SessionSummary, Store


def _error(status: int, code: str, detail: Optional[str] = None) -> JSONResponse:
    body = {"error": code}
    if detail:
        body["detail"] = detail
    return JSONResponse(body, status_code=status)


def _session_json(summary: SessionSummary) -> dict:
    return {
        "session_id": summary.session_id,
        "charger_id": summary.charger_id,
        "energy_wh": summary.energy_wh,
        "status": summary.status,
    }


def create_app(store: Optional[Store] = None) -> FastAPI:
    """Build the app around a store. Tests pass a fresh Store each time,
    so no state leaks between tests."""
    store = store or Store()
    app = FastAPI(title="Charger heartbeat & session service")
    app.state.store = store

    # The frontend runs on another port (another origin), so the browser
    # needs CORS headers to let it call this API. Read-only data, so "*" is fine.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def ingest_one(raw: Any) -> Tuple[int, dict]:
        """Validate and store one event. Returns (status code, body)."""
        try:
            event = parse_event(raw)
        except InvalidEvent as exc:
            # The only reason to reject. parse_event raised before anything
            # was stored, so nothing from this event is kept.
            return 400, {"error": "malformed_event", "detail": str(exc)}

        if event is None:
            # Other type (e.g. status_notification): accept, don't store.
            return 200, {"status": "ignored"}

        if store.add(event):
            return 201, {"status": "accepted", "event_id": event.event_id}
        # Retry of an event we already have: still 2xx, so the charger
        # stops retrying, but no state changes.
        return 200, {"status": "duplicate", "event_id": event.event_id}

    # ---- 1. POST /events --------------------------------------------------
    @app.post("/events")
    async def post_events(request: Request):
        # Read the body ourselves instead of using a Pydantic model: FastAPI's
        # automatic validation answers 422, but the brief requires 400.
        try:
            body = await request.json()
        except Exception:
            return _error(400, "invalid_json")

        # Bonus: a JSON array is processed event by event. Each event gets the
        # same treatment as a single POST; we report what happened to each.
        if isinstance(body, list):
            summary = {"accepted": 0, "duplicates": 0, "ignored": 0, "rejected": []}
            for index, raw in enumerate(body):
                status, result = ingest_one(raw)
                if status == 400:
                    summary["rejected"].append({"index": index, "detail": result["detail"]})
                elif result["status"] == "accepted":
                    summary["accepted"] += 1
                elif result["status"] == "duplicate":
                    summary["duplicates"] += 1
                else:
                    summary["ignored"] += 1
            return JSONResponse(summary, status_code=200)

        status, result = ingest_one(body)
        return JSONResponse(result, status_code=status)

    # ---- 2. GET /chargers/offline?at=... ----------------------------------
    @app.get("/chargers/offline")
    def offline(at: Optional[str] = None):
        # `at` is required. Missing or unparseable -> 400.
        moment = parse_timestamp(at)
        if moment is None:
            return _error(400, "invalid_at", "`at` is required and must be ISO-8601 with a UTC offset")
        return {"at": format_timestamp(moment), "offline": store.offline_chargers(moment)}

    # ---- 3. GET /sessions/{session_id}/energy -----------------------------
    @app.get("/sessions/{session_id}/energy")
    def session_energy(session_id: str):
        summary = store.session(session_id)
        if summary is None:
            return _error(404, "unknown_session")
        if summary.status == MISSING_START:
            return _error(409, "missing_start")
        return _session_json(summary)

    # ---- 4. GET /chargers?at=... (feeds the frontend) ---------------------
    @app.get("/chargers")
    def chargers(at: Optional[str] = None):
        if at is None:
            # Default: the latest event timestamp ingested.
            moment = store.latest_timestamp()
            if moment is None:
                return {"at": None, "chargers": []}  # nothing ingested yet
        else:
            moment = parse_timestamp(at)
            if moment is None:
                return _error(400, "invalid_at", "`at` must be ISO-8601 with a UTC offset")

        rows = [
            {
                "charger_id": row["charger_id"],
                "status": "online" if row["online"] else "offline",
                "last_heartbeat": format_timestamp(row["last_heartbeat"]) if row["last_heartbeat"] else None,
                "first_seen": format_timestamp(row["first_seen"]),
            }
            for row in store.chargers(moment)
        ]
        return {"at": format_timestamp(moment), "chargers": rows}

    # ---- 5. GET /sessions (feeds the frontend) ----------------------------
    @app.get("/sessions")
    def sessions():
        # Same summaries as endpoint 3; missing_start shows energy_wh: null.
        return {"sessions": [_session_json(s) for s in store.sessions()]}

    return app
