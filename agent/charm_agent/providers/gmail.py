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
    return [_report_errors(tool) for tool in _client().tools.get(settings.user_id, tools=GMAIL_TOOLS)]


def _report_errors(tool: Any) -> Any:
    """Composio raises on failure (no linked account, bad arguments). Hand the agent the message instead."""
    run = tool.func

    def guarded(**kwargs: Any) -> Any:
        try:
            return run(**kwargs)
        except Exception as error:  # Boundary: an outside service.
            return f"Error: {error}"

    tool.func = guarded
    return tool


def gmail_connected() -> bool:
    if not gmail_available():
        return False
    accounts = _client().connected_accounts.list(
        user_ids=[settings.user_id], toolkit_slugs=["gmail"], statuses=["ACTIVE"]
    )
    return len(accounts.items) > 0


def gmail_connect_url() -> str:
    """A Google sign-in link for the configured user."""
    session = _client().create(user_id=settings.user_id, toolkits=["gmail"])
    return session.authorize("gmail").redirect_url
