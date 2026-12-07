"""Layer 1: types. Data shapes only. No logic."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Settings:
    agent_url: str
    host: str
    port: int
    api_base: str
    api_key_id: str
    api_secret: str
    from_number: str
    webhook_secret: str
    allowed_numbers: frozenset[str]


@dataclass(frozen=True)
class Inbound:
    """One text message received from a person."""

    sender: str
    text: str
    message_id: str


# The agent's HTTP API, as a function: (path, JSON body) -> the events it streams back.
AgentCall = Callable[[str, dict[str, Any]], Iterator[dict[str, Any]]]

# What the conversation waits on the person to answer, in order: [{"name": ..., "type": "approval" | "secret_request"}].
Waiting = Callable[[], list[dict[str, Any]]]

__all__ = ["AgentCall", "Inbound", "Settings", "Waiting"]
