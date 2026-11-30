"""Layer 6: runtime. Runs one live turn and turns it into a stream of events. Imports: service."""

import asyncio
import json
import logging
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from ..service import (
    ChatRequest,
    Event,
    ResumeRequest,
    SECRET_TOOL,
    SecretEntry,
    SecretFill,
    SecretNew,
    Settings,
    VaultError,
    build_agent,
    check_request,
    gmail_available,
    gmail_connect_url,
    gmail_connected,
    gmail_tools,
    linkedin_available,
    linkedin_sign_in,
    linkedin_signed_in,
    open_linkedin,
    resume_input,
    save_secret,
    settings,
    vault_delete,
    vault_entries,
)

_log = logging.getLogger("uvicorn.error")

_agent = None
_stack: AsyncExitStack | None = None
_gmail: list[Any] = []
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
    _agent = build_agent([*_gmail, *_linkedin])
    if previous:
        await previous.aclose()


async def startup(accounts: bool = True) -> None:
    """Build the agent once. LinkedIn tools open only if someone is already signed in; the session stays open until shutdown().

    accounts=False builds the agent with no Gmail or LinkedIn tools at all. Evals use it,
    so a test run can never read or act on the user's real accounts.
    """
    global _agent, _gmail, _linkedin_state
    if not accounts:
        _agent = build_agent([])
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
    _agent = build_agent([*_gmail, *_linkedin])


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
        "linkedin": {
            "available": linkedin_available(),
            "connected": _linkedin_state == "connected",
            "connecting": _linkedin_state == "connecting",
            "error": _linkedin_error,
        },
    }


async def shutdown() -> None:
    global _agent, _stack, _gmail, _linkedin, _linkedin_state, _linkedin_error
    if _stack:
        await _stack.aclose()
    _agent, _stack, _gmail, _linkedin = None, None, [], []
    _linkedin_state, _linkedin_error = "disconnected", None


# Open vault forms: token -> (label, kind, site, expiry, thread). The token reaches the page with
# the request and never reaches the model, so only the person looking at the form can fill it.
_secret_requests: dict[str, tuple[str, str, str, float, str]] = {}
_SECRET_REQUEST_SECONDS = 15 * 60


def _close_secret_requests(thread_id: str) -> None:
    """A conversation that moves on, by a save or a decline, leaves no form behind that still works."""
    now = time.monotonic()
    for token in [t for t, r in _secret_requests.items() if r[4] == thread_id or r[3] < now]:
        del _secret_requests[token]


def _open_secret_request(args: Any, thread_id: str) -> dict[str, str] | None:
    """Start a vault form for one request_secret call. None if the request is not a valid one."""
    try:
        label, kind, site = check_request(
            *(str((args or {}).get(name, "")) for name in ("label", "kind", "domain"))
        )
    except VaultError:
        return None
    token = secrets.token_urlsafe(32)
    _secret_requests[token] = (label, kind, site, time.monotonic() + _SECRET_REQUEST_SECONDS, thread_id)
    return {"token": token, "label": label, "kind": kind, "domain": site}


def fill_secret(fill: SecretFill) -> SecretEntry:
    """Save what the user typed into a vault form. The form closes only once the save works."""
    request = _secret_requests.get(fill.token)
    if request is None or request[3] < time.monotonic():
        raise VaultError("This form has expired. Ask the agent again.")
    label, kind, site, _, _ = request
    entry = save_secret(label, kind, site, fill.username, fill.value)
    _secret_requests.pop(fill.token, None)
    return entry


def add_secret(new: SecretNew) -> SecretEntry:
    """Save a secret the user typed into the vault list."""
    return save_secret(new.label, new.kind, new.domain, new.username, new.value)


def secrets_saved() -> list[SecretEntry]:
    return vault_entries()


def forget_secret(entry_id: str) -> bool:
    return vault_delete(entry_id)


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
    _close_secret_requests(thread_id)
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
                            pause = {
                                "id": match[0] if match else f"approval-{interrupt.id}",
                                "name": request["name"],
                                "input": _as_text(request.get("args")),
                            }
                            form = _open_secret_request(request.get("args"), thread_id) if request["name"] == SECRET_TOOL else None
                            # An invalid secret request falls back to a plain approval; the tool then explains why.
                            yield {"type": "secret_request", **pause, **form} if form else {"type": "approval", **pause}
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
    "SecretEntry",
    "SecretFill",
    "SecretNew",
    "Settings",
    "VaultError",
    "add_secret",
    "connect_linkedin",
    "connections",
    "fill_secret",
    "forget_secret",
    "gmail_connect_url",
    "linkedin_ready",
    "resume_turn",
    "run_turn",
    "secrets_saved",
    "settings",
    "shutdown",
    "startup",
]
