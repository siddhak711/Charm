"""Gmail through Composio. One Composio account (ours); each user links their own Gmail."""

from typing import Any

from . import _composio
from ._composio import available as gmail_available

GMAIL_TOOLS = [
    "GMAIL_FETCH_EMAILS",
    "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID",
    "GMAIL_LIST_THREADS",
    "GMAIL_CREATE_EMAIL_DRAFT",
    "GMAIL_SEND_EMAIL",
]
GMAIL_NEEDS_APPROVAL = {"GMAIL_SEND_EMAIL"}
# Everything that changes the mailbox. Evals record these instead of running them.
GMAIL_WRITES = {"GMAIL_SEND_EMAIL", "GMAIL_CREATE_EMAIL_DRAFT"}


def gmail_tools() -> list[Any]:
    """The Gmail tools, acting as the configured user. Empty without a Composio key."""
    return _composio.tools(GMAIL_TOOLS)


def gmail_connected() -> bool:
    return _composio.connected("gmail")


def gmail_connect_url() -> str:
    """A Google sign-in link for the configured user."""
    return _composio.connect_url("gmail")
