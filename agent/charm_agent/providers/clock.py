"""The user's clock. The agent runs on the user's machine, so the machine's timezone is the user's."""

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import HumanMessage

_SHORT = {"EST": "ET", "EDT": "ET", "CST": "CT", "CDT": "CT", "MST": "MT", "MDT": "MT", "PST": "PT", "PDT": "PT"}
# A message that already carries a time line. Evals put their own pretend time there.
_STAMPED = re.compile(r"\[(Mon|Tue|Wed|Thu|Fri|Sat|Sun) [A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M[^\]\n]*\]")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _pinned() -> str:
    # Evals set CHARM_AGENT_NOW so a task can take place on a chosen day.
    return os.environ.get("CHARM_AGENT_NOW", "")


def local_now() -> datetime:
    """This moment on the user's own clock. UTC only if that is where the user is."""
    if _pinned():
        moment = datetime.fromisoformat(_pinned())
        # A pretend time keeps the offset it was written with. Without one, it is local time.
        return moment if moment.tzinfo else moment.astimezone()
    return _utc_now().astimezone()


def _zone_name() -> str:
    """The machine's timezone by name, like America/New_York. Empty when it cannot be told."""
    name = os.environ.get("TZ", "").lstrip(":")
    if not name:
        parts = Path("/etc/localtime").resolve().parts
        name = "/".join(parts[parts.index("zoneinfo") + 1 :]) if "zoneinfo" in parts else ""
    try:
        return name if name and ZoneInfo(name) else ""
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return ""


def session_clock() -> tuple[str, str]:
    """(IANA timezone name, now as ISO 8601 with offset) for a trace's session record. Without a
    named zone it falls back to the clock's own abbreviation, or UTC."""
    moment = local_now()
    return _zone_name() or moment.tzname() or "UTC", moment.isoformat(timespec="seconds")


def clock_text() -> str:
    """The user's local date and time: ISO 8601 with its UTC offset, the weekday, and the timezone's name."""
    moment = local_now()
    zone = "" if _pinned() else _zone_name()
    return f"{moment.isoformat(timespec='seconds')} {moment:%A}" + (f", {zone}" if zone else "")


def stamp(moment: datetime) -> str:
    """The line put in front of a user message: [Sat Dec 5, 2026, 10:10 PM ET]."""
    zone = moment.tzname() or ""
    line = f"[{moment:%a %b} {moment.day}, {moment.year}, {moment.hour % 12 or 12}:{moment:%M %p} {_SHORT.get(zone, zone)}]"
    return line.replace(" ]", "]")


class StampTurns(AgentMiddleware):
    """Starts each new user message with the user's local date and time.

    Without it the model has no date at all and guesses one, or reasons in UTC: late in the
    evening, "tomorrow" then lands a day late. The line is stored with the message, so earlier
    turns keep the time they were sent at.
    """

    def before_agent(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        messages = state.get("messages") or []
        last = messages[-1] if messages else None
        if not isinstance(last, HumanMessage):
            return None
        content = last.content
        first = content if isinstance(content, str) else next((b.get("text", "") for b in content if isinstance(b, dict)), "")
        if _STAMPED.match(first):
            return None
        line = stamp(local_now())
        stamped = f"{line}\n{content}" if isinstance(content, str) else [{"type": "text", "text": line}, *content]
        # Same id, so this replaces the message rather than adding a second one.
        return {"messages": [last.model_copy(update={"content": stamped})]}

    async def abefore_agent(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return self.before_agent(state, runtime)
