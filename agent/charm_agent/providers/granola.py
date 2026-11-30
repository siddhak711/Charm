"""Granola meeting notes through Composio. Read only: the agent looks notes up and never changes them."""

from typing import Any

from . import _composio
from ._composio import available as granola_available

GRANOLA_TOOLS = [
    "GRANOLA_MCP_LIST_MEETINGS",  # Meetings in a time range, newest first.
    "GRANOLA_MCP_SEARCH_MEETINGS",  # By topic, keyword, person or date, over titles, summaries and notes.
    "GRANOLA_MCP_GET_MEETINGS",  # Notes, summary and attendees for up to 10 meetings.
    "GRANOLA_MCP_SEARCH_TRANSCRIPTS",  # Words or quotes in what was said. Paid Granola plans.
    "GRANOLA_MCP_GET_MEETING_TRANSCRIPT",  # The full transcript. Paid Granola plans.
]


def granola_tools() -> list[Any]:
    """The Granola tools, acting as the configured user. Empty without a Composio key."""
    return _composio.tools(GRANOLA_TOOLS)


def granola_connected() -> bool:
    return _composio.connected("granola_mcp")


def granola_connect_url() -> str:
    """A Granola sign-in link for the configured user."""
    return _composio.connect_url("granola_mcp")
