"""Tells the agent when it repeats a tool call, word for word, that already failed: the same call fails the
same way, and each try costs time the turn may not have."""

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, ToolMessage

REPEATED = (
    "\n\n[You already made this exact call in this chat and it failed. Repeating it unchanged will not help:"
    " change the arguments, use a different tool, or tell the user what is blocking you.]"
)


def failed(message: Any) -> bool:
    """Whether a tool result reports a failure."""
    if not isinstance(message, ToolMessage):
        return False
    text = message.content if isinstance(message.content, str) else str(message.content)
    return message.status == "error" or text.lstrip().lower().startswith(("error", "not saved", "blocked"))


def failed_before(messages: list[Any], name: str, args: dict[str, Any]) -> bool:
    """Whether an identical call (same tool, same arguments) earlier in the chat came back as a failure."""
    same = {
        call["id"]
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
        if call["name"] == name and call["args"] == args
    }
    return any(isinstance(m, ToolMessage) and m.tool_call_id in same and failed(m) for m in messages)


def _mark(request: Any, result: Any) -> Any:
    if not failed(result):
        return result
    call = request.tool_call
    messages = (getattr(request, "state", None) or {}).get("messages") or []
    if not failed_before(messages, call["name"], call["args"]):
        return result
    content = result.content
    if isinstance(content, str):
        return result.model_copy(update={"content": content + REPEATED})
    return result.model_copy(update={"content": [*content, {"type": "text", "text": REPEATED.strip()}]})


class NoteRepeats(AgentMiddleware):
    def wrap_tool_call(self, request: Any, handler: Callable[[Any], Any]) -> Any:
        return _mark(request, handler(request))

    async def awrap_tool_call(self, request: Any, handler: Callable[[Any], Awaitable[Any]]) -> Any:
        return _mark(request, await handler(request))
