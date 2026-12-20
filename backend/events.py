"""Event validation and timestamp handling.

Everything about "what does a valid event look like" lives here, so the store
and the HTTP layer never have to deal with raw JSON.

Rule from the brief (section 04): the ONLY reason to reject an event is a
missing required field. Unknown event types are accepted and ignored.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

# --- Event types -----------------------------------------------------------

HEARTBEAT = "heartbeat"
SESSION_START = "session_start"
METER_VALUE = "meter_value"
SESSION_STOP = "session_stop"

SESSION_TYPES = frozenset({SESSION_START, METER_VALUE, SESSION_STOP})
KNOWN_TYPES = frozenset({HEARTBEAT}) | SESSION_TYPES

# Fields every one of the four known types must carry (section 03 table).
BASE_FIELDS = ("event_id", "type", "charger_id", "timestamp")
# Extra fields that only session events must carry.
SESSION_FIELDS = ("session_id", "meter_wh")


class InvalidEvent(ValueError):
    """Raised when an event is missing a field its type requires -> HTTP 400."""


@dataclass(frozen=True)
class Event:
    """A validated event of one of the four known types.

    frozen=True: once validated, an event never changes. That's what makes
    "same event_id = same event" safe to rely on.
    """

    event_id: str
    type: str
    charger_id: str
    timestamp: datetime  # always timezone-aware and converted to UTC
    session_id: Optional[str] = None  # session events only
    meter_wh: Optional[int] = None  # session events only


# --- Timestamps ------------------------------------------------------------

# Matches the fractional-seconds part, e.g. ".5" or ".123" or ".123456789".
_FRACTION = re.compile(r"\.(\d+)")
# Matches an offset written without a colon at the end, e.g. "+0530".
_OFFSET_NO_COLON = re.compile(r"([+-]\d{2})(\d{2})$")


def parse_timestamp(value: Any) -> Optional[datetime]:
    """Turn an ISO-8601 string into an aware UTC datetime, or None if invalid.

    Why not just datetime.fromisoformat()? On Python 3.9/3.10 it rejects
    "Z" and only accepts exactly 3 or 6 fraction digits. Chargers send "Z",
    "+05:30" and sometimes milliseconds, so we normalise first.

    Converting to UTC here means every comparison later is between instants,
    never between strings ("08:00Z" and "13:30+05:30" are the same moment).
    """
    if not isinstance(value, str):
        return None
    text = value.strip()

    # "Z" means UTC; spell it as an offset fromisoformat understands.
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"

    # "+0530" -> "+05:30"
    text = _OFFSET_NO_COLON.sub(r"\1:\2", text)

    # Pad/trim the fraction to exactly 6 digits (microseconds).
    match = _FRACTION.search(text)
    if match:
        micros = (match.group(1) + "000000")[:6]
        text = text[: match.start()] + "." + micros + text[match.end():]

    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None

    # No offset = we can't know which instant it is, so treat it as invalid.
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def format_timestamp(moment: datetime) -> str:
    """Render an instant as ISO-8601 in UTC with a trailing "Z".

    Keeps milliseconds/microseconds only when they're non-zero, so we print
    "08:26:54Z" rather than "08:26:54.000000+00:00".
    """
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond == 0:
        spec = "seconds"
    elif moment.microsecond % 1000 == 0:
        spec = "milliseconds"
    else:
        spec = "microseconds"
    return moment.isoformat(timespec=spec).replace("+00:00", "Z")


# --- Validation ------------------------------------------------------------


def _non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _as_meter(value: Any) -> Optional[int]:
    """meter_wh must be an integer. bool is a subclass of int in Python, so
    reject it explicitly. A float like 1234.0 is accepted as 1234."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def parse_event(raw: Any) -> Optional[Event]:
    """Validate one raw JSON event.

    Returns:
        Event  - for the four known types, when every required field is present.
        None   - for any other type: accepted and ignored, nothing stored.
    Raises:
        InvalidEvent - a required field is missing (or unusable) -> HTTP 400.

    A field counts as "missing" if it's absent, null, an empty string, or the
    wrong type (e.g. a timestamp we can't parse). We can't store something we
    can't use, and storing half an event would break "nothing from it stored".
    """
    if not isinstance(raw, dict):
        raise InvalidEvent("event must be a JSON object")

    # Without a type we can't tell which fields are required, so reject.
    # (Assumption, see README: an event with no type is malformed, not "other".)
    event_type = raw.get("type")
    if not _non_empty_str(event_type):
        raise InvalidEvent("missing required field: type")

    # Other types (e.g. status_notification) have no required fields here.
    if event_type not in KNOWN_TYPES:
        return None

    missing = []

    for name in ("event_id", "charger_id"):
        if not _non_empty_str(raw.get(name)):
            missing.append(name)

    timestamp = parse_timestamp(raw.get("timestamp"))
    if timestamp is None:
        missing.append("timestamp")

    session_id = None
    meter_wh = None
    if event_type in SESSION_TYPES:
        session_id = raw.get("session_id")
        if not _non_empty_str(session_id):
            missing.append("session_id")
        meter_wh = _as_meter(raw.get("meter_wh"))
        if meter_wh is None:
            missing.append("meter_wh")

    if missing:
        raise InvalidEvent("missing required field(s): " + ", ".join(missing))

    return Event(
        event_id=raw["event_id"],
        type=event_type,
        charger_id=raw["charger_id"],
        timestamp=timestamp,
        session_id=session_id,
        meter_wh=meter_wh,
    )
