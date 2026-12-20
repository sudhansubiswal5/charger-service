# Charger heartbeat & session service

A small API that ingests charger events in any order and answers two questions:
**which chargers have gone silent**, and **how much energy a session delivered**.
It comes with a read-only frontend for the operations team.

Python + FastAPI. Everything is stored in memory. Tests use pytest.

---

## Prerequisites

- **Python 3.9 or newer** (tested on 3.9 and 3.10). `python3 --version` to check.
- Nothing else. The frontend uses only the Python standard library, so there's no Node or npm.

## Install

Each block runs from the project folder.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Storage

**In-memory.** There's nothing to install, create or migrate. Every start is an empty
store; to reset, stop the API and start it again.

## Run the API (http://localhost:8000)

```bash
cd backend
source .venv/bin/activate
python main.py
# Other port: PORT=9000 python main.py
```

## Run the frontend (http://localhost:3000)

In a second terminal. No install step, and no virtualenv needed.

```bash
cd frontend
API_URL=http://localhost:8000 python3 serve.py
# Other port: FRONTEND_PORT=3001 API_URL=http://localhost:8000 python3 serve.py
```

`API_URL` defaults to `http://localhost:8000` if you leave it out.

## Run the tests

```bash
cd backend
source .venv/bin/activate
python -m pytest
```

The two tests in `test_sample_file.py` replay the real `charger_events.json` and run the
section 08 checks. That file is confidential, so it isn't committed. Put it in the project
root (next to this README) and those tests run; without it they're skipped.

## Check a running API against the data file

With the API running:

```bash
cd backend
python scripts/replay.py ../charger_events.json            # posts the file twice, runs section 08 checks
python scripts/replay.py ../charger_events.json --api http://localhost:9000
```

---

## Layout

```
backend/
  main.py            entry point: reads PORT, starts uvicorn
  app.py             routes, status codes, JSON shapes (endpoints 1-5)
  events.py          validation + timestamp parsing (the "what's valid" rules)
  store.py           in-memory store; every answer computed at query time
  tests/             one test per rule, named after the case
  scripts/replay.py  replays the data file against a running API
frontend/
  serve.py           stdlib static server; generates /config.js from API_URL
  public/            index.html, app.js, style.css
```

## API

| Endpoint | Success | Errors |
|---|---|---|
| `POST /events` | `201` new, `200` duplicate or ignored type. A JSON array is also accepted (bonus). | `400` missing required field |
| `GET /chargers/offline?at=…` | `200 {"at", "offline": [sorted ids]}` | `400` missing/invalid `at` |
| `GET /sessions/{id}/energy` | `200 {"session_id", "charger_id", "energy_wh", "status"}` | `404` unknown, `409 {"error": "missing_start"}` |
| `GET /chargers?at=…` | `200 {"at", "chargers": [...]}`. `at` defaults to the latest event timestamp. | `400` invalid `at` |
| `GET /sessions` | `200 {"sessions": [...]}`. Missing-start sessions have `energy_wh: null`. | |

---

## Decisions and trade-offs

> TODO (Sudhansu): rewrite this section in your own words. The brief asks for decisions
> "in the candidate's own words", and the interview will probe them.

- **Store raw events, compute answers when asked.** `ingest` only files the event (plus a
  sorted heartbeat list and a running `first_seen` minimum per charger). Energy, status and
  offline-ness are worked out on every query. That's what makes the answers independent of
  arrival order: a late `session_start` lands in its session and the next query uses it.
  `test_answers_do_not_depend_on_arrival_order` replays the same events in 22 different orders
  and checks that every answer is identical.
- **In-memory storage.** The brief allows it, the data is small, and every run must start empty
  anyway. Trade-off: a restart loses everything. That's acceptable for the exercise but wouldn't
  be for real billing (there I'd use SQLite or Postgres with a unique index on `event_id`).
- **Dedupe on `event_id` before anything else is touched.** `Store.add` returns early on a seen
  `event_id`, so a retry can't change any answer. The first copy wins.
- **Validate first, then dedupe.** A malformed body gets a 400 even if its `event_id` was seen
  before, and a rejected event never "uses up" its `event_id`.
- **Timestamps become aware UTC datetimes at the edge** (`events.parse_timestamp`). From there on
  everything compares instants. Normalising "Z", "+0530" and any number of fraction digits keeps
  it working on Python 3.9, whose `fromisoformat` rejects those.
- **Exact time arithmetic.** Offline uses `at - latest_heartbeat <= timedelta(seconds=300)`, with
  no floats, so exactly 300 s is online and 300.001 s is offline.
- **Request bodies parsed by hand, not with a Pydantic model.** FastAPI's automatic validation
  answers 422; the brief requires 400.
- **One lock around the store.** Requests are tiny, so a single lock is simpler than anything
  finer-grained and can't deadlock.
- **Frontend with zero dependencies.** It's a stdlib server plus plain JS, so there's nothing to
  install, and the reviewers' setup is one command. The page does no logic beyond adding up the
  session list for the dashboard totals. The time picker is read as UTC to match every time
  shown on the page.

**Chose not to do:** persistence, authentication, pagination, live updates (refresh is enough per
the brief), or a JS framework.

## Assumptions (where the brief was unclear)

- **An event with no `type` is malformed (400)**, not "another type". Without a type we can't tell
  which fields it needed, and `type` is listed as required for all four types.
- **A required field that's `null`, empty, or unusable counts as missing.** That covers a timestamp
  we can't parse, a timestamp with no UTC offset (it could be any of 24 instants), and a
  non-integer `meter_wh`. Storing something we can't use would break "nothing from it stored".
  `meter_wh` given as a whole-number float (`1234.0`) is accepted as `1234`.
- **Other event types need no fields at all**, so `{"type": "status_notification"}` gets a 200.
- **A duplicate `event_id` with a different body** keeps the first version (same id = same event).
- **If a session has two different starts (different `event_id`s)**, the earliest by timestamp is
  used. With two stops, the latest is used. On a timestamp tie, the higher meter reading counts
  as later, since the meter never decreases.
- **A missing-start session's `charger_id`** (shown in `GET /sessions`) comes from its earliest
  stop or meter_value.
- **In-progress energy uses the latest meter_value by timestamp**, exactly as the brief says, even
  if that reading is timestamped before the start.
- **`POST /events` with an array** processes each element independently and returns 200 with
  counts and the indexes it rejected.
- **`GET /chargers` on an empty store** returns `{"at": null, "chargers": []}`.

## AI notes

> TODO (Sudhansu): add what *you* reviewed and changed after reading the code.

**What the AI wrote:** this project was generated with Claude (Anthropic) from the brief: the
backend, tests, replay script, frontend and this README. Every file is commented so each block
says what it does and why.

**Bugs an AI tool put in, and how they were caught:**

1. **A wrong expectation in a test.** `test_chargers_defaults_at_to_latest_event_timestamp` first
   expected CHG-1 to be *online*, but its heartbeat was 600 s before the latest event, so by the
   brief's rule it's offline. The service was right and the test was wrong. It was caught because
   the test failed against the implementation; reading the 300 s rule again showed which side was
   wrong. The test now uses a heartbeat 240 s before the latest event, with a comment saying so.
2. **The frontend's time picker silently used local time.** The first version turned the
   `datetime-local` value into UTC with `new Date(value).toISOString()`, which reads it as
   *browser-local* time. In IST, picking 08:40 queried 03:10 UTC, while every table on the page
   shows UTC. It was caught by opening the page in a headless browser and seeing "Showing status
   at 03:10 UTC" (with zero chargers) after choosing 08:40. The picker is now read as UTC and
   labelled "Status at (UTC)".
