"""Gmail through Composio. One Composio account (ours); each user links their own Gmail."""

from functools import cache
from typing import Any

from composio import Composio
from composio_langchain import LangchainProvider

from ..repo import settings

GMAIL_TOOLS = [
    "GMAIL_FETCH_EMAILS",
    "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID",
    "GMAIL_LIST_THREADS",
    "GMAIL_CREATE_EMAIL_DRAFT",
    "GMAIL_SEND_EMAIL",
]
GMAIL_NEEDS_APPROVAL = {"GMAIL_SEND_EMAIL"}


def gmail_available() -> bool:
    return bool(settings.composio_api_key)


@cache
def _client() -> Composio:
    return Composio(api_key=settings.composio_api_key, provider=LangchainProvider())


def gmail_tools() -> list[Any]:
    """The Gmail tools, acting as the configured user. Empty without a Composio key."""
    if not gmail_available():
        return []
    return list(_client().tools.get(settings.user_id, tools=GMAIL_TOOLS))


def gmail_connected() -> bool:
    if not gmail_available():
        return False
    accounts = _client().connected_accounts.list(
        user_ids=[settings.user_id], toolkit_slugs=["gmail"], statuses=["ACTIVE"]
    )
    return len(accounts.items) > 0


def gmail_connect_url() -> str:
    """A Google sign-in link for the configured user."""
    request = _client().toolkits.authorize(user_id=settings.user_id, toolkit="gmail")
    return request.redirect_url
