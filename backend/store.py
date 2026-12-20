"""In-memory event store.

Design rule from the brief: "Store each valid event when it arrives and work
out answers when they are asked for." So ingest() only files the event away
(plus cheap indexes), and every answer is computed at query time from what's
stored. That's what makes the answers independent of arrival order: a late
session_start or an old heartbeat simply lands in the right place and the
next query sees it.

Why in-memory: the brief says it's fine, the data is small (thousands of
events), and every run must start from empty state anyway. The trade-off is
that a restart loses everything, which is acceptable for this exercise.
"""

import threading
from bisect import bisect_right, insort
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from events import HEARTBEAT, METER_VALUE, SESSION_START, SESSION_STOP, Event

# A charger is online if its latest heartbeat is at most this old.
# Exactly 300 s is still online; 300.001 s is offline.
HEARTBEAT_TIMEOUT = timedelta(seconds=300)

# Session statuses returned by the API.
COMPLETED = "completed"
IN_PROGRESS = "in_progress"
MISSING_START = "missing_start"


@dataclass
class ChargerState:
    """Everything we keep per charger."""

    # Timestamp of the earliest valid event of the four types. Kept as a
    # running minimum, so it's correct whatever order events arrive in.
    first_seen: datetime
    # Heartbeat timestamps, kept sorted so "latest heartbeat at or before
    # `at`" is a binary search instead of a scan.
    heartbeats: List[datetime] = field(default_factory=list)


@dataclass
class SessionState:
    """Raw session events, grouped by type. Nothing is pre-computed:
    energy and status are worked out on every query."""

    starts: List[Event] = field(default_factory=list)
    meters: List[Event] = field(default_factory=list)
    stops: List[Event] = field(default_factory=list)


@dataclass(frozen=True)
class SessionSummary:
    """The answer for one session, shared by GET /sessions/{id}/energy and
    GET /sessions so the two can never disagree."""

    session_id: str
    charger_id: str
    status: str
    energy_wh: Optional[int]  # None when the start is missing


class Store:
    def __init__(self) -> None:
        # One lock around all reads and writes. Requests are tiny, so a
        # single lock is simpler than anything finer-grained and can't deadlock.
        self._lock = threading.Lock()
        # Every valid event, keyed by event_id. This is also the dedupe set.
        self._events: Dict[str, Event] = {}
        self._chargers: Dict[str, ChargerState] = {}
        self._sessions: Dict[str, SessionState] = {}
        # Latest event timestamp ingested (default `at` for GET /chargers).
        self._latest_timestamp: Optional[datetime] = None

    # --- Writing -----------------------------------------------------------

    def add(self, event: Event) -> bool:
        """Store a validated event. Returns True if new, False if duplicate.

        A duplicate (same event_id) is a retry, not new information, so it
        returns before touching any state. That's the whole guarantee that
        "a duplicate must not change any answer".
        """
        with self._lock:
            if event.event_id in self._events:
                return False
            self._events[event.event_id] = event

            # Onboarding: any valid event of the four types makes a charger
            # known, whichever type it is. Keep the earliest timestamp.
            charger = self._chargers.get(event.charger_id)
            if charger is None:
                charger = ChargerState(first_seen=event.timestamp)
                self._chargers[event.charger_id] = charger
            elif event.timestamp < charger.first_seen:
                charger.first_seen = event.timestamp

            if event.type == HEARTBEAT:
                insort(charger.heartbeats, event.timestamp)
            else:
                # A meter_value or stop can arrive before its start: just
                # file it. The session exists from its first event of any kind.
                session = self._sessions.setdefault(event.session_id, SessionState())
                if event.type == SESSION_START:
                    session.starts.append(event)
                elif event.type == METER_VALUE:
                    session.meters.append(event)
                elif event.type == SESSION_STOP:
                    session.stops.append(event)

            if self._latest_timestamp is None or event.timestamp > self._latest_timestamp:
                self._latest_timestamp = event.timestamp
            return True

    # --- Chargers ----------------------------------------------------------

    @staticmethod
    def _latest_heartbeat(charger: ChargerState, at: datetime) -> Optional[datetime]:
        """Latest heartbeat timestamped at or before `at`, or None.
        Heartbeats after `at` don't count (they hadn't happened yet)."""
        index = bisect_right(charger.heartbeats, at)
        return charger.heartbeats[index - 1] if index else None

    @classmethod
    def _is_online(cls, charger: ChargerState, at: datetime) -> bool:
        """Only heartbeats keep a charger online; session events don't."""
        latest = cls._latest_heartbeat(charger, at)
        return latest is not None and at - latest <= HEARTBEAT_TIMEOUT

    def offline_chargers(self, at: datetime) -> List[str]:
        """Charger IDs that are offline at `at`, sorted.

        A charger is only considered if it had sent a valid event at or
        before `at` (first_seen <= at). Then it's offline if it has no
        heartbeat at or before `at`, or the latest one is > 300 s old.
        """
        with self._lock:
            return sorted(
                charger_id
                for charger_id, charger in self._chargers.items()
                if charger.first_seen <= at and not self._is_online(charger, at)
            )

    def chargers(self, at: datetime) -> List[dict]:
        """Every charger known at `at`, sorted by ID, with status
        (same rule as offline_chargers), last_heartbeat and first_seen."""
        with self._lock:
            rows = []
            for charger_id in sorted(self._chargers):
                charger = self._chargers[charger_id]
                if charger.first_seen > at:
                    continue  # not known yet at this moment
                rows.append(
                    {
                        "charger_id": charger_id,
                        "online": self._is_online(charger, at),
                        "last_heartbeat": self._latest_heartbeat(charger, at),
                        "first_seen": charger.first_seen,
                    }
                )
            return rows

    def latest_timestamp(self) -> Optional[datetime]:
        with self._lock:
            return self._latest_timestamp

    # --- Sessions ----------------------------------------------------------

    @staticmethod
    def _summarise(session_id: str, session: SessionState) -> SessionSummary:
        """Work out status and energy for one session from its raw events.

        Order of checks matters:
          1. no start            -> missing_start (we can't bill what we can't measure)
          2. stop has arrived    -> completed, stop reading - start reading
          3. otherwise           -> in_progress, latest meter_value (by
                                    timestamp, not arrival) - start, or 0
        """
        # Sort key: timestamp first, meter reading as a tie-breaker. The
        # meter never decreases, so on a timestamp tie the higher reading is
        # the later one.
        def by_time(event: Event):
            return (event.timestamp, event.meter_wh)

        # If a session somehow has more than one start (different event_ids),
        # use the earliest; for stops, the latest. See README assumptions.
        start = min(session.starts, key=by_time) if session.starts else None

        # charger_id comes from the start when we have one; otherwise from
        # the earliest of the other events, so missing_start rows still show it.
        if start is not None:
            charger_id = start.charger_id
        else:
            charger_id = min(session.stops + session.meters, key=by_time).charger_id

        if start is None:
            return SessionSummary(session_id, charger_id, MISSING_START, None)

        if session.stops:
            stop = max(session.stops, key=by_time)
            return SessionSummary(session_id, charger_id, COMPLETED, stop.meter_wh - start.meter_wh)

        if session.meters:
            latest = max(session.meters, key=by_time)
            return SessionSummary(session_id, charger_id, IN_PROGRESS, latest.meter_wh - start.meter_wh)

        return SessionSummary(session_id, charger_id, IN_PROGRESS, 0)

    def session(self, session_id: str) -> Optional[SessionSummary]:
        """Summary for one session, or None if we've never seen it."""
        with self._lock:
            session = self._sessions.get(session_id)
            return self._summarise(session_id, session) if session else None

    def sessions(self) -> List[SessionSummary]:
        """Every known session, sorted by session_id."""
        with self._lock:
            return [self._summarise(sid, self._sessions[sid]) for sid in sorted(self._sessions)]
