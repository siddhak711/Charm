"""Shared Composio plumbing for the Google connectors. One Composio account (ours); each user links their own."""

from functools import cache
from typing import Any

from composio import Composio
from composio_langchain import LangchainProvider

from ..repo import settings


def available() -> bool:
    return bool(settings.composio_api_key)


@cache
def client() -> Composio:
    return Composio(api_key=settings.composio_api_key, provider=LangchainProvider())


def tools(slugs: list[str]) -> list[Any]:
    """The given tools, acting as the configured user. Empty without a Composio key."""
    if not available():
        return []
    return [report_errors(tool) for tool in client().tools.get(settings.user_id, tools=slugs)]


def report_errors(tool: Any) -> Any:
    """Composio raises on failure (no linked account, bad arguments). Hand the agent the message instead."""
    run = tool.func

    def guarded(**kwargs: Any) -> Any:
        try:
            return run(**kwargs)
        except Exception as error:  # Boundary: an outside service.
            if "no connected account" in str(error).lower():
                return (
                    f"Error: {error}. The user has not linked this account. Do not say the task ran: tell them "
                    "to connect it with the Connect button on this step or in the Connections menu, then ask again."
                )
            return f"Error: {error}"

    tool.func = guarded
    return tool


def connected(toolkit: str) -> bool:
    if not available():
        return False
    accounts = client().connected_accounts.list(
        user_ids=[settings.user_id], toolkit_slugs=[toolkit], statuses=["ACTIVE"]
    )
    return len(accounts.items) > 0


def connect_url(toolkit: str) -> str:
    """A Google sign-in link for the configured user."""
    session = client().create(user_id=settings.user_id, toolkits=[toolkit])
    return session.authorize(toolkit).redirect_url
