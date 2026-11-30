"""Layer 6: runtime. Runs one live turn and turns it into a stream of events. Imports: service."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from ..service import (
    ChatRequest,
    Event,
    ResumeRequest,
    WRITE_TOOLS,
    Settings,
    build_agent,
    contained,
    calendar_available,
    calendar_connect_url,
    calendar_connected,
    calendar_tools,
    drive_available,
    drive_connect_url,
    drive_connected,
    drive_tools,
    gmail_available,
    gmail_connect_url,
    gmail_connected,
    gmail_tools,
    granola_available,
    granola_connect_url,
    granola_connected,
    granola_tools,
    linkedin_available,
    linkedin_sign_in,
    linkedin_signed_in,
    open_linkedin,
    resume_input,
    settings,
)

_log = logging.getLogger("uvicorn.error")

_agent = None
_stack: AsyncExitStack | None = None
_gmail: list[Any] = []
_drive: list[Any] = []
_calendar: list[Any] = []
_granola: list[Any] = []
# Set by evals: every account tool call is offered here first. None in normal use.
_contain: Callable[[str, dict[str, Any]], str | None] | None = None
_wrapped: set[int] = set()  # Tools already put under containment, so none is wrapped twice.
_extra: list[Any] = []  # Tools an eval adds to stand in for accounts that are not connected.


def _tools() -> list[Any]:
    """Every account tool now loaded. Under containment each one asks the eval first, and one
    that changes anything never runs for real."""
    tools = [*_gmail, *_drive, *_calendar, *_granola, *_linkedin]
    if _contain:
        for tool in tools:
            if id(tool) not in _wrapped:
                contained(tool, _contain, write=tool.name in WRITE_TOOLS)
                _wrapped.add(id(tool))
    have = {tool.name for tool in tools}
    return [*tools, *[tool for tool in _extra if tool.name not in have]]


def add_tools(tools: list[Any]) -> None:
    """Give the agent more tools and rebuild it. Evals use this for stand-in account tools; a
    tool the agent already has under the same name is kept and the stand-in is left out."""
    global _agent
    _extra.extend(tools)
    _agent = build_agent(_tools())
_linkedin: list[Any] = []
_linkedin_state = "disconnected"  # disconnected | connecting | connected
_linkedin_error: str | None = None


def linkedin_ready() -> bool:
    return bool(_linkedin)


async def _open_linkedin_tools() -> None:
    """Replace the LinkedIn session with a fresh one and rebuild the agent around its tools."""
    global _agent, _stack, _linkedin
    stack = AsyncExitStack()
    try:
        tools = await open_linkedin(stack)
    except BaseException:
        await stack.aclose()
        raise
    previous, _stack, _linkedin = _stack, stack, tools
    # In-flight turns finish on the old agent. The checkpointer is shared, so conversations carry over.
    _agent = build_agent(_tools())
    if previous:
        await previous.aclose()


async def startup(accounts: bool = True, contain: Callable[[str, dict[str, Any]], str | None] | None = None) -> None:
    """Build the agent once. LinkedIn tools open only if someone is already signed in; the session stays open until shutdown().

    accounts=False builds the agent with no account tools at all.

    contain is for evals: every account tool call is offered to contain(name, arguments) first.
    Text back is the tool's result. None back lets a tool that only reads run as normal; a tool
    that would send, change or delete something never runs, whatever comes back.
    """
    global _agent, _gmail, _drive, _calendar, _granola, _linkedin_state, _contain
    _contain = contain
    if not accounts:
        _agent = build_agent(_tools())
        return
    if linkedin_available() and await asyncio.to_thread(linkedin_signed_in):
        try:
            await _open_linkedin_tools()
            _linkedin_state = "connected"
        except Exception as error:  # Boundary: a broken LinkedIn server must not stop the agent.
            _log.error("LinkedIn tools unavailable, starting without them: %s: %s", type(error).__name__, error)
    if gmail_available():
        try:
            _gmail = gmail_tools()
        except Exception as error:  # Boundary: a Composio outage must not stop the agent.
            _log.error("Gmail tools unavailable, starting without them: %s: %s", type(error).__name__, error)
    if drive_available():
        try:
            _drive = drive_tools()
        except Exception as error:  # Boundary: a Composio outage must not stop the agent.
            _log.error("Drive tools unavailable, starting without them: %s: %s", type(error).__name__, error)
    if calendar_available():
        try:
            _calendar = calendar_tools()
        except Exception as error:  # Boundary: a Composio outage must not stop the agent.
            _log.error("Calendar tools unavailable, starting without them: %s: %s", type(error).__name__, error)
    if granola_available():
        try:
            _granola = granola_tools()
        except Exception as error:  # Boundary: a Composio outage must not stop the agent.
            _log.error("Granola tools unavailable, starting without them: %s: %s", type(error).__name__, error)
    _agent = build_agent(_tools())


def loaded_tools() -> list[str]:
    """Names of the account tools the agent has right now."""
    return sorted(tool.name for tool in _tools())


async def connect_linkedin() -> None:
    """Sign in through the server's browser window, then add the LinkedIn tools to the running agent."""
    global _linkedin_state, _linkedin_error
    if _linkedin_state == "connecting":
        return
    _linkedin_state, _linkedin_error = "connecting", None
    try:
        await linkedin_sign_in()
        await _open_linkedin_tools()
    except Exception as error:  # Boundary: report any failure to the page instead of crashing the task.
        _linkedin_state, _linkedin_error = "disconnected", str(error) or type(error).__name__
        _log.error("LinkedIn connect failed: %s: %s", type(error).__name__, error)
    else:
        _linkedin_state = "connected"


def connections() -> dict[str, dict[str, Any]]:
    """Which outside accounts can be linked, and which already are."""
    available = gmail_available()
    return {
        "gmail": {"available": available, "connected": available and gmail_connected()},
        "drive": {"available": drive_available(), "connected": drive_available() and drive_connected()},
        "calendar": {"available": calendar_available(), "connected": calendar_available() and calendar_connected()},
        "granola": {"available": granola_available(), "connected": granola_available() and granola_connected()},
        "linkedin": {
            "available": linkedin_available(),
            "connected": _linkedin_state == "connected",
            "connecting": _linkedin_state == "connecting",
            "error": _linkedin_error,
        },
    }


async def shutdown() -> None:
    global _agent, _stack, _gmail, _drive, _calendar, _granola, _linkedin, _linkedin_state, _linkedin_error, _contain
    if _stack:
        await _stack.aclose()
    _agent, _stack, _gmail, _drive, _calendar, _granola, _linkedin = None, None, [], [], [], [], []
    _contain = None
    _wrapped.clear()
    _extra.clear()
    _linkedin_state, _linkedin_error = "disconnected", None


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(isinstance(b, dict) and b.get("type") == "text" for b in value):
        return "\n".join(str(b.get("text", "")) for b in value)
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


def _search_events(chunk: AIMessage, seen: set[str]) -> list[Event]:
    """Web search runs on the model provider's side, so it arrives as content blocks, not tool messages."""
    if not isinstance(chunk.content, list):
        return []
    events: list[Event] = []
    for block in chunk.content:
        if not isinstance(block, dict):
            continue
        kind, call_id = block.get("type"), block.get("id") or block.get("tool_use_id") or ""
        if kind == "server_tool_use" and block.get("name") == "web_search":
            # Sent once when the search starts, and again (same id) once its query is complete.
            query = (block.get("input") or {}).get("query", "")
            if call_id not in seen or query:
                seen.add(call_id)
                events.append({"type": "tool", "id": call_id, "name": "web_search", "input": query})
        elif kind == "web_search_tool_result" and call_id in seen:
            results = block.get("content")
            sources = [f"{r.get('title')}\n{r.get('url')}" for r in results if isinstance(r, dict)] if isinstance(results, list) else []
            events.append({"type": "tool_result", "id": call_id, "output": "\n\n".join(sources) or "no results"})
    return events


async def _stream(graph_input: Any, thread_id: str) -> AsyncIterator[Event]:
    config = {"configurable": {"thread_id": thread_id}}
    searches: set[str] = set()
    calls: list[tuple[str, str]] = []  # (id, name) of every tool call this turn, for matching approvals
    try:
        async for mode, data in _agent.astream(graph_input, config=config, stream_mode=["messages", "updates"]):
            if mode == "messages":
                chunk, meta = data
                # Only the main agent's own output. Subagent output stays inside its tool result.
                if not isinstance(chunk, AIMessageChunk) or meta.get("lc_agent_name"):
                    continue
                for event in _search_events(chunk, searches):
                    yield event
                if chunk.text:
                    yield {"type": "text", "text": str(chunk.text)}
                continue

            for node, update in data.items():
                if node == "__interrupt__":
                    for interrupt in update:
                        for request in interrupt.value.get("action_requests", []):
                            match = next((c for c in calls if c[1] == request["name"]), None)
                            if match:
                                calls.remove(match)
                            yield {
                                "type": "approval",
                                "id": match[0] if match else f"approval-{interrupt.id}",
                                "name": request["name"],
                                "input": _as_text(request.get("args")),
                            }
                    continue
                for message in _messages(update):
                    if isinstance(message, AIMessage):
                        for event in _search_events(message, searches):
                            if event["type"] == "tool":
                                yield event
                        for call in message.tool_calls:
                            call_id = call["id"] or ""
                            calls.append((call_id, call["name"]))
                            yield {"type": "tool", "id": call_id, "name": call["name"], "input": _as_text(call["args"])}
                    elif isinstance(message, ToolMessage):
                        yield {"type": "tool_result", "id": message.tool_call_id, "output": _as_text(message.content)}
    except Exception as error:  # Boundary: report every failure to the client as an event.
        yield {"type": "error", "message": f"{type(error).__name__}: {error}"}


def run_turn(request: ChatRequest) -> AsyncIterator[Event]:
    """Stream one turn: text as it is written, each tool call and result, and any approval requests."""
    return _stream({"messages": [{"role": "user", "content": request.message}]}, request.thread_id)


def resume_turn(request: ResumeRequest) -> AsyncIterator[Event]:
    """Continue a turn that paused for approval."""
    return _stream(resume_input(request.decisions), request.thread_id)


__all__ = [
    "ChatRequest",
    "Event",
    "ResumeRequest",
    "Settings",
    "add_tools",
    "connect_linkedin",
    "calendar_connect_url",
    "connections",
    "drive_connect_url",
    "gmail_connect_url",
    "granola_connect_url",
    "linkedin_ready",
    "loaded_tools",
    "resume_turn",
    "run_turn",
    "settings",
    "shutdown",
    "startup",
]
