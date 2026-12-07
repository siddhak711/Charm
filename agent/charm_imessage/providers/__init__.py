"""Layer 4: providers. The outside world: Sendblue (iMessage) and the Charm agent's HTTP API. Imports: repo."""

import hmac
import json
import urllib.request
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs

from ..repo import *  # noqa: F403
from ..repo import Inbound, number, settings
from ..repo import __all__ as _repo


def _post(url: str, body: dict[str, Any], headers: dict[str, str], timeout: float):
    request = urllib.request.Request(
        url, data=json.dumps(body).encode(), headers={"content-type": "application/json", **headers}, method="POST"
    )
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 - URLs come from settings.


def _sendblue(path: str, body: dict[str, Any]) -> None:
    headers = {"sb-api-key-id": settings.api_key_id, "sb-api-secret-key": settings.api_secret}
    with _post(f"{settings.api_base}{path}", {**body, "from_number": settings.from_number}, headers, 30):
        pass


def send_text(to: str, text: str) -> None:
    _sendblue("/send-message", {"number": to, "content": text})


def send_typing(to: str) -> None:
    """Show the typing bubble. Cosmetic, so a failure is ignored."""
    try:
        _sendblue("/send-typing-indicator", {"number": to})
    except OSError:
        pass


def _authorized(headers: dict[str, str], query: str) -> bool:
    """The secret may arrive in the webhook URL (?secret=) or in any header Sendblue sets it in."""
    secret = settings.webhook_secret.encode()
    offered = [*parse_qs(query).get("secret", []), *headers.values()]
    return bool(secret) and any(hmac.compare_digest(value.encode(), secret) for value in offered)


def parse_inbound(headers: dict[str, str], query: str, body: bytes) -> Inbound | None:
    """A Sendblue "receive" webhook as an Inbound. None for anything that is not a 1:1 text from a person.

    Raises PermissionError on a wrong secret and ValueError on a body that is not a JSON object.
    """
    if not _authorized(headers, query):
        raise PermissionError
    try:
        data = json.loads(body)
    except ValueError as error:
        raise ValueError("body is not JSON") from error
    if not isinstance(data, dict):
        raise ValueError("body is not a JSON object")
    text = str(data.get("content") or "").strip()
    sender = number(str(data.get("from_number") or ""))
    if data.get("is_outbound") or data.get("group_id") or not text or not sender:
        return None
    return Inbound(sender=sender, text=text, message_id=str(data.get("message_handle") or ""))


def agent_waiting() -> list[dict[str, Any]]:
    """What the conversation waits on the person to answer, whichever screen it was asked on."""
    with urllib.request.urlopen(f"{settings.agent_url}/waiting", timeout=30) as response:  # noqa: S310 - URL from settings.
        return json.loads(response.read())


def agent_call(path: str, body: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """POST to the Charm agent and yield the events it streams back, one JSON object per line."""
    with _post(f"{settings.agent_url}{path}", body, {}, 600) as response:
        for line in response:
            if line.strip():
                yield json.loads(line)


__all__ = [*_repo, "agent_call", "agent_waiting", "parse_inbound", "send_text", "send_typing"]
