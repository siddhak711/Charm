"""Gmail through Composio. One Composio account (ours); each user links their own Gmail."""

import asyncio
from typing import Any

from ..repo import settings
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


# Mail the mail watcher never reads: Gmail's promotions, social and forum tabs, the person's own mail, and
# GitHub's notifications (code review bots and the person's own pull requests fill the inbox otherwise).
WATCH_QUERY = (
    "in:inbox newer_than:2d -from:me -category:promotions -category:social -category:forums"
    " -from:notifications@github.com"
)
WATCH_COUNT = 50


def _fetch_mail(query: str, count: int) -> list[dict[str, Any]]:
    result = _composio.client().tools.execute(
        "GMAIL_FETCH_EMAILS",
        {"query": query, "max_results": count, "include_payload": False, "verbose": False},
        user_id=settings.user_id,
        dangerously_skip_version_check=True,
    )
    if not result.get("successful"):
        raise RuntimeError(f"Gmail did not answer: {result.get('error')}")
    return [
        {
            "id": str(message.get("messageId") or ""),
            "sender": str(message.get("sender") or ""),
            "subject": str(message.get("subject") or ""),
            "text": str(message.get("messageText") or message.get("preview") or ""),
            "labels": list(message.get("labelIds") or []),
        }
        for message in (result.get("data") or {}).get("messages") or []
        if message.get("messageId")
    ]


async def fetch_mail(query: str = WATCH_QUERY, count: int = WATCH_COUNT) -> list[dict[str, Any]]:
    """The newest mail matching `query`, newest first: id, sender, subject, text, labels. Raises when Gmail
    is not linked or does not answer."""
    return await asyncio.to_thread(_fetch_mail, query, count)
