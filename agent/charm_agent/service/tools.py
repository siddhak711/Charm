"""Custom tools for the agent. Add a function here and list it in TOOLS."""

from datetime import datetime, timezone


def current_time() -> str:
    """Return the current date and time in UTC, ISO 8601."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


TOOLS = [current_time]
