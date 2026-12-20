# Plan: charger heartbeat & session service

## Stack
- Python 3.9+, FastAPI + uvicorn for the API (port 8000 / $PORT)
- In-memory store (dicts + sorted lists), guarded by a lock. Starts empty every run.
- pytest + FastAPI TestClient for tests
- Frontend: plain HTML/JS served by a tiny stdlib Python server (port 3000 / $FRONTEND_PORT, reads $API_URL)

## Layout
```
backend/
  main.py          entry point (reads PORT)
  app.py           routes + HTTP status codes
  events.py        validation + timestamp parsing (Z, +05:30, millis)
  store.py         in-memory store; answers computed at query time
  tests/           one test per rule in section 04
  scripts/replay.py  posts charger_events.json to a running API and runs section 08 checks
frontend/
  serve.py         static server + /config.js with API_URL
  index.html       Dashboard / Chargers / Sessions
README.md
```

## Steps
1. Validation: required fields per type -> 400, nothing stored. Unknown types -> 2xx, ignored.
2. Dedupe on event_id (validate first, then dedupe). Duplicates -> 2xx, no state change.
3. Timestamps parsed to aware UTC datetimes; compare instants, never strings.
4. Charger onboarding = earliest valid event of the four types (first_seen).
5. Offline: known at `at` AND (no heartbeat <= at OR at - latest_hb > 300s). Sorted list.
6. Energy: 404 unknown / 409 missing_start / completed (stop - start) / in_progress (latest meter by timestamp - start, else 0).
7. Endpoints 4-5 (GET /chargers, GET /sessions) + frontend.
8. Tests named after each case; replay the sample file twice and check section 08 numbers.
9. README: install, storage, run, tests, decisions, assumptions, AI notes.
10. Commit as we go; keep .git in the folder.
