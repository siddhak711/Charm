"""Keeps saved secrets out of what the model reads: every tool result is scrubbed on its way back."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage
from langgraph.types import Command

from ..repo import vault_redact


def _scrub_content(content: Any) -> Any:
    if isinstance(content, str):
        return vault_redact(content)
    if isinstance(content, list):
        return [_scrub_content(part) for part in content]
    if isinstance(content, dict):
        # Text blocks, and any other block that carries strings. Picture data is left as it is.
        return {key: value if key in ("data", "base64") else _scrub_content(value) for key, value in content.items()}
    return content


def _scrub(result: Any) -> Any:
    if isinstance(result, ToolMessage):
        return result.model_copy(update={"content": _scrub_content(result.content)})
    if isinstance(result, Command) and isinstance(result.update, dict):
        messages = result.update.get("messages")
        if isinstance(messages, list):
            result.update["messages"] = [_scrub(message) for message in messages]
    return result


class RedactSecrets(AgentMiddleware):
    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        return _scrub(handler(request))

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        return _scrub(await handler(request))
