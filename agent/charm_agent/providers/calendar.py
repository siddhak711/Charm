"""Google Calendar through Composio. One Composio account (ours); each user links their own calendar."""

from typing import Any

from . import _composio
from ._composio import available as calendar_available

CALENDAR_TOOLS = [
    "GOOGLECALENDAR_FIND_EVENT",
    "GOOGLECALENDAR_FIND_FREE_SLOTS",
    "GOOGLECALENDAR_QUICK_ADD",  # A plain event from a sentence. Cannot invite anyone.
    "GOOGLECALENDAR_CREATE_EVENT",  # Can invite attendees (emails them by default).
    "GOOGLECALENDAR_PATCH_EVENT",  # Edits an event, can change attendees, and accepts or declines an invite.
    "GOOGLECALENDAR_DELETE_EVENT",
]
CALENDAR_NEEDS_APPROVAL = {"GOOGLECALENDAR_CREATE_EVENT", "GOOGLECALENDAR_PATCH_EVENT", "GOOGLECALENDAR_DELETE_EVENT"}
# Everything that changes the calendar. Evals record these instead of running them.
CALENDAR_WRITES = CALENDAR_NEEDS_APPROVAL | {"GOOGLECALENDAR_QUICK_ADD"}


def calendar_tools() -> list[Any]:
    """The Calendar tools, acting as the configured user. Empty without a Composio key."""
    return _composio.tools(CALENDAR_TOOLS)


def calendar_connected() -> bool:
    return _composio.connected("googlecalendar")


def calendar_connect_url() -> str:
    """A Google sign-in link for the configured user."""
    return _composio.connect_url("googlecalendar")
