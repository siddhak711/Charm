"""Layer 6: runtime. Runs one live turn and turns it into a stream of events. Imports: service."""

import json
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from ..service import ChatRequest, ErrorEvent, Event, Settings, build_agent, files_from_state, files_to_state, settings

_agent = None


def _get_agent():
    global _agent
    if _agent is None:
        _agent = build_agent()
    return _agent


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except TypeError:
        return str(value)


def _messages(update: Any) -> list[Any]:
    if not isinstance(update, dict):
        return []
    messages = update.get("messages", [])
    messages = getattr(messages, "value", messages)
    return messages if isinstance(messages, list) else [messages]


async def run_turn(request: ChatRequest) -> AsyncIterator[Event]:
    """Stream one turn: text as it is written, each tool call, each tool result."""
    config = {"configurable": {"thread_id": request.thread_id}}
    payload = {"messages": [{"role": "user", "content": request.message}]}
    try:
        async for mode, data in _get_agent().astream(payload, config=config, stream_mode=["messages", "updates"]):
            if mode == "messages":
                chunk, meta = data
                # Only the main agent's own words. Subagent text stays inside its tool result.
                if isinstance(chunk, AIMessageChunk) and not meta.get("lc_agent_name") and chunk.text:
                    yield {"type": "text", "text": str(chunk.text)}
            elif mode == "updates":
                for update in data.values():
                    for message in _messages(update):
                        if isinstance(message, AIMessage):
                            for call in message.tool_calls:
                                yield {
                                    "type": "tool",
                                    "id": call["id"] or "",
                                    "name": call["name"],
                                    "input": _as_text(call["args"]),
                                }
                        elif isinstance(message, ToolMessage):
                            yield {"type": "tool_result", "id": message.tool_call_id, "output": _as_text(message.content)}
    except Exception as error:  # Boundary: report every failure to the client as an event.
        failure: ErrorEvent = {"type": "error", "message": f"{type(error).__name__}: {error}"}
        yield failure


async def seed_files(thread_id: str, files: dict[str, str]) -> None:
    """Put files into a thread's virtual file system, normally before its first turn."""
    await _get_agent().aupdate_state({"configurable": {"thread_id": thread_id}}, files_to_state(files))


async def read_files(thread_id: str) -> dict[str, str]:
    """A thread's virtual file system as it stands now: path -> text."""
    state = await _get_agent().aget_state({"configurable": {"thread_id": thread_id}})
    return files_from_state(state.values)


__all__ = ["ChatRequest", "Event", "Settings", "read_files", "run_turn", "seed_files", "settings"]
