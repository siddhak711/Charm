"""Layer 6: runtime. Runs one live turn and turns it into a stream of events. Imports: service."""

import asyncio
import hashlib
import json
import logging
import re
import secrets
import time
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langchain_core.tools import StructuredTool

from ..service import (
    Decision,
    folder_file,
    MESSAGES_TOOLS,
    ChatRequest,
    Event,
    ResumeRequest,
    IssueReport,
    WRITE_TOOLS,
    Settings,
    browser_available,
    browser_sign_in,
    browser_tools,
    build_agent,
    close_browser,
    contained,
    current_harness,
    calendar_available,
    calendar_connect_url,
    calendar_connected,
    calendar_tools,
    drive_available,
    drive_connect_url,
    drive_connected,
    drive_tools,
    SECRET_TOOL,
    SecretEntry,
    SecretFill,
    SecretNew,
    VaultError,
    check_request,
    gmail_available,
    gmail_connect_url,
    gmail_connected,
    gmail_tools,
    granola_available,
    granola_connect_url,
    granola_connected,
    granola_tools,
    linkedin_available,
    messages_available,
    linkedin_sign_in,
    linkedin_signed_in,
    open_linkedin,
    open_state,
    Preferences,
    approval_problem,
    asks_anyway,
    read_preferences,
    resume_input,
    save_secret,
    harness_view,
    session_record,
    version_in_use,
    write_preferences,
    settings,
    vault_delete,
    vault_entries,
    MAIN_THREAD,
    Answer,
    Say,
    FeedEvent,
    NOTICED_FILE,
    Inbox,
    Note,
    NoteEvent,
    Triage,
    Verdict,
    remember_note,
    note_message,
    triage,
    calendar_notes,
    fetch_calendar,
    fetch_mail,
    mail_notes,
    Waiting,
    feed_read,
    feed_write
)

_log = logging.getLogger("uvicorn.error")

_agent = None
_stack: AsyncExitStack | None = None
# The saved conversations, open from startup(persist=True) to shutdown(). None keeps them in memory.
_state: AsyncExitStack | None = None
_saver: Any = None
_gmail: list[Any] = []
_drive: list[Any] = []
_calendar: list[Any] = []
_granola: list[Any] = []
_texts: list[Any] = []
_browser: list[Any] = []
_browser_signing_in = False
_browser_error: str | None = None
# Set by evals: write tools report here instead of acting. None in normal use.
_contain: Callable[[str, dict[str, Any]], str] | None = None
# Set by replays: every account tool, reads included, answers from here instead of the account.
_replay: Callable[[str, dict[str, Any]], str] | None = None


def _tools() -> list[Any]:
    """Every account tool now loaded. Under containment, the ones that change anything only record.
    Under replay, none of them reach the outside world: each answers from the replay."""
    tools = [*_gmail, *_drive, *_calendar, *_granola, *_texts, *_linkedin, *_browser]
    if _replay:
        return [contained(tool, _replay) for tool in tools]
    if _contain:
        tools = [contained(tool, _contain) if tool.name in WRITE_TOOLS else tool for tool in tools]
    return tools


def _build_agent() -> Any:
    # With no saver open, build_agent keeps its own: conversations in memory.
    return build_agent(_tools(), saver=_saver) if _saver else build_agent(_tools())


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
    _agent = _build_agent()
    if previous:
        await previous.aclose()


async def startup(
    accounts: bool = True,
    contain: Callable[[str, dict[str, Any]], str] | None = None,
    replay: Callable[[str, dict[str, Any]], str] | None = None,
    persist: bool = False,
) -> None:
    """Build the agent once. LinkedIn tools open only if someone is already signed in; the session stays open until shutdown().

    accounts=False builds the agent with no account tools at all, and a browser that is signed in nowhere.

    contain is for evals: every tool that would send, change or delete something in an account
    calls contain(name, arguments) instead and returns what it answers. Reading still works.

    replay is for replays of recorded conversations: every account tool, reading ones too, calls
    replay(name, arguments) and returns what it answers. Nothing reaches a real account.

    persist=True saves every conversation to settings.state_db until shutdown(), so a restart
    carries on from there. Only the server asks for it: evals, replays and tests keep conversations
    in memory and never touch the user's saved ones.
    """
    global _agent, _gmail, _drive, _calendar, _granola, _texts, _browser, _linkedin_state, _contain, _replay, _state, _saver
    _contain, _replay = contain, replay
    if persist and _state is None:
        _state = AsyncExitStack()
        _saver = await _state.enter_async_context(open_state(settings.state_db))
    if browser_available():
        # With no accounts the browser keeps no profile either: the public web only, no sign-ins.
        _browser = browser_tools(saved_profile=accounts)
    if not accounts:
        _agent = _build_agent()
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
    if await asyncio.to_thread(messages_available):
        _texts = [StructuredTool.from_function(read) for read in MESSAGES_TOOLS]
    else:
        _log.info("Messages tools off: this process cannot read the Messages database (needs Full Disk Access)")
    _agent = _build_agent()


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


async def connect_browser(url: str = "") -> None:
    """Show the agent's browser in a window so the person can sign in to sites. Ends when they close it."""
    global _browser_signing_in, _browser_error
    if _browser_signing_in:
        return
    _browser_signing_in, _browser_error = True, None
    try:
        await browser_sign_in(url)
    except Exception as error:  # Boundary: report any failure to the page instead of crashing the task.
        _browser_error = str(error) or type(error).__name__
        _log.error("Browser sign-in failed: %s: %s", type(error).__name__, error)
    finally:
        _browser_signing_in = False


def connections() -> dict[str, dict[str, Any]]:
    """Which outside accounts can be linked, and which already are."""
    available = gmail_available()
    return {
        "gmail": {"available": available, "connected": available and gmail_connected()},
        "drive": {"available": drive_available(), "connected": drive_available() and drive_connected()},
        "calendar": {"available": calendar_available(), "connected": calendar_available() and calendar_connected()},
        "granola": {"available": granola_available(), "connected": granola_available() and granola_connected()},
        # Local, no sign-in: on when this process can read the Mac's Messages database.
        "messages": {"available": bool(_texts), "connected": bool(_texts)},
        "browser": {"available": browser_available(), "connecting": _browser_signing_in, "error": _browser_error},
        "linkedin": {
            "available": linkedin_available(),
            "connected": _linkedin_state == "connected",
            "connecting": _linkedin_state == "connecting",
            "error": _linkedin_error,
        },
    }


async def shutdown() -> None:
    global _agent, _stack, _gmail, _drive, _calendar, _granola, _texts, _linkedin, _linkedin_state, _linkedin_error, _contain
    global _browser, _browser_error, _replay, _state, _saver
    if _stack:
        await _stack.aclose()
    if _state:
        await _state.aclose()
    _state, _saver = None, None
    await close_browser()
    _agent, _stack, _gmail, _drive, _calendar, _granola, _texts, _linkedin = None, None, [], [], [], [], [], []
    _browser, _browser_error = [], None
    _contain, _replay = None, None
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
    if isinstance(value, list) and any(isinstance(b, dict) and b.get("type") == "image" for b in value):
        # A screenshot. The picture itself is for the model; the page and the transcript get a marker.
        return "\n".join("[image]" if b.get("type") == "image" else str(b.get("text", "")) for b in value if isinstance(b, dict))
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


def failure_reply(error: BaseException, done: list[str]) -> str:
    """What the user reads when a turn fails: what happened, in plain words, and what was done before it."""
    names = " ".join(type(e).__name__ for e in (error, error.__cause__, error.__context__) if e is not None)
    if "Timeout" in names or isinstance(error, TimeoutError):
        what = "A service I was waiting on took too long to answer, even after retrying, so I had to stop."
    else:
        what = f"Something went wrong and I had to stop ({type(error).__name__})."
    if not done:
        return f"\n\n{what} Nothing was done yet. Ask again and I will start over."
    counted: dict[str, int] = {}
    for name in done:
        counted[name] = counted.get(name, 0) + 1
    steps = ", ".join(f"{name} x{count}" if count > 1 else name for name, count in counted.items())
    return f"\n\n{what} Before that I ran: {steps}. Ask me to continue and I will pick up from there."


def _cause_chain(error: BaseException) -> str:
    """Every exception behind a failure, with the address each was talking to when it knows one:
    a bare "ReadTimeout" names no service."""
    found: list[str] = []
    seen: BaseException | None = error
    while seen is not None and len(found) < 6:
        try:
            request = getattr(seen, "request", None)  # httpx raises when the request was never set.
        except RuntimeError:
            request = None
        where = f" [{request.method} {request.url.copy_with(query=None)}]" if request is not None else ""
        found.append(f"{type(seen).__name__}{where}: {seen}")
        seen = seen.__cause__ or seen.__context__
    return " <- ".join(found)


def _trace_name(thread_id: str) -> str:
    """The trace file a conversation writes to. The one conversation never ends, so it gets a file a day:
    the self-improvement loop reads each file as one chat."""
    if thread_id == MAIN_THREAD:
        return f"{MAIN_THREAD}-{datetime.now().date().isoformat()}"
    return thread_id if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", thread_id) else hashlib.sha256(thread_id.encode()).hexdigest()[:32]


def _trace(thread_id: str, record: dict[str, Any]) -> bool:
    """Append one line to this conversation's trace, for the self-improvement loop (charm_improve).
    Never breaks a chat: a failed write is logged and dropped. True if the line was written."""
    if settings.traces_dir is None:
        return False
    line = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "thread_id": thread_id, **record}
    try:
        settings.traces_dir.mkdir(parents=True, exist_ok=True)
        with (settings.traces_dir / f"{_trace_name(thread_id)}.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError as error:
        _log.warning("could not write trace: %s", error)
        return False
    return True


def _args(record: dict[str, Any]) -> dict[str, Any]:
    """The arguments of a tool or approval event as an object. They travel as text: JSON for most
    tools, the bare query for web_search."""
    if record.get("name") == "web_search":
        return {"query": record.get("input", "")}
    try:
        parsed = json.loads(record.get("input", ""))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


# trace file -> digest of the session record last written to it, started_local aside.
_sessions: dict[str, str] = {}
_MAX_SESSIONS = 1000


def _trace_session(thread_id: str) -> None:
    """Write the thread's session record if it is new or anything in it changed since the last one."""
    if settings.traces_dir is None:
        return
    try:
        record, left_out = session_record()
    except Exception as error:  # Boundary: a trace must never break a chat.
        _log.warning("could not build the session record: %s: %s", type(error).__name__, error)
        return
    if left_out:
        record = {**record, "memory_omitted": left_out}
    digest = hashlib.sha256(json.dumps({k: v for k, v in record.items() if k != "started_local"}, sort_keys=True).encode()).hexdigest()
    name = _trace_name(thread_id)
    if _sessions.get(name) == digest:
        return
    if _trace(thread_id, {"type": "session", **record}):
        _sessions.pop(name, None)
        _sessions[name] = digest
        if len(_sessions) > _MAX_SESSIONS:
            del _sessions[next(iter(_sessions))]


async def _traced(events: AsyncIterator[Event], thread_id: str) -> AsyncIterator[Event]:
    """Pass every event through, logging it. Text chunks are joined into one record per run of text."""
    text: list[str] = []
    try:
        async for event in events:
            if event["type"] == "text":
                text.append(event["text"])
            else:
                if text:
                    _trace(thread_id, {"type": "text", "text": "".join(text)})
                    text = []
                # A secret form's token is a one-time credential: log only that a form was shown.
                record = {k: v for k, v in event.items() if k != "token"}
                if event["type"] in ("tool", "approval"):
                    record["args"] = _args(record)
                _trace(thread_id, record)
            yield event
    except asyncio.CancelledError:
        # Stopped by the user or by the server shutting down: say so, or the trace just ends mid-turn.
        if text:
            _trace(thread_id, {"type": "text", "text": "".join(text)})
            text = []
        _trace(thread_id, {"type": "stopped"})
        raise
    finally:
        if text:
            _trace(thread_id, {"type": "text", "text": "".join(text)})


async def _stream(graph_input: Any, thread_id: str) -> AsyncIterator[Event]:
    """One turn, through to its end or to approvals the user has to answer. In bypass mode, a batch of
    approvals that asks_anyway lets through is answered "approve" here and the turn goes on."""
    while True:
        pauses: list[Event] = []
        async for event in _stream_once(graph_input, thread_id, pauses):
            yield event
        if not pauses:
            return
        # A call that cannot work as given is answered here, rejected with the reason, and never shown.
        reasons = [await approval_problem(p["name"], p["input"], thread_id) for p in pauses]
        if all(reasons):
            for pause, reason in zip(pauses, reasons, strict=True):
                _trace(thread_id, {"type": "refused", "id": pause["id"], "name": pause["name"], "reason": reason})
            graph_input = resume_input(["reject"] * len(pauses), reasons)
            continue
        if any(reasons):
            _held_reasons[thread_id] = reasons
            pauses = [p for p, reason in zip(pauses, reasons, strict=True) if not reason]
        # A turn a note started never approves by itself: an email must not approve what it asked for.
        auto = read_preferences().bypass and not _outside and all(
            p["type"] == "approval" and asks_anyway(p["name"], p["input"], thread_id) is None for p in pauses
        )
        if not auto:
            for pause in pauses:
                yield pause
            return
        # Logged as if the user had approved, so the trace replays the same turn, and marked as bypass.
        for pause in pauses:
            _trace(thread_id, {**pause, "args": _args(dict(pause))})
        _trace(thread_id, {"type": "decisions", "decisions": ["approve"] * len(pauses), "bypass": True})
        graph_input = _answer(thread_id, ["approve"] * len(pauses))


# thread -> the reasons a paused batch's broken calls were refused, "" for each one the user was shown.
_held_reasons: dict[str, list[str]] = {}


def _answer(thread_id: str, decisions: list[Any]) -> Any:
    """The resume input for the user's decisions on the calls they were shown, with the broken calls held back
    from them put back in their places as rejected."""
    reasons = _held_reasons.pop(thread_id, None)
    if not reasons:
        return resume_input(decisions)
    given = iter(decisions)
    return resume_input([next(given, "reject") if not reason else "reject" for reason in reasons], reasons)


async def _stream_once(graph_input: Any, thread_id: str, pauses: list[Event]) -> AsyncIterator[Event]:
    """Stream the graph until it ends or pauses. Approval requests are put in pauses, not yielded."""
    config = {"configurable": {"thread_id": thread_id}}
    searches: set[str] = set()
    calls: list[tuple[str, str]] = []  # (id, name) of every tool call this turn, for matching approvals
    done: list[str] = []  # Names of every tool called this turn, for the reply if the turn fails.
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
                            pauses.append({"type": "secret_request", **pause, **form} if form else {"type": "approval", **pause})
                    continue
                for message in _messages(update):
                    if isinstance(message, AIMessage):
                        for event in _search_events(message, searches):
                            if event["type"] == "tool":
                                yield event
                        for call in message.tool_calls:
                            call_id = call["id"] or ""
                            calls.append((call_id, call["name"]))
                            done.append(call["name"])
                            yield {"type": "tool", "id": call_id, "name": call["name"], "input": _as_text(call["args"])}
                    elif isinstance(message, ToolMessage):
                        yield {"type": "tool_result", "id": message.tool_call_id, "output": _as_text(message.content)}
    except Exception as error:  # Boundary: report every failure to the client as an event.
        _log.exception("turn failed in %s", thread_id)
        # The user always gets a reply, even when the model or a tool never answered.
        yield {"type": "text", "text": failure_reply(error, done)}
        yield {"type": "error", "message": f"{type(error).__name__}: {error}", "detail": _cause_chain(error)}


def _follow_harness() -> None:
    """Rebuild the agent if promote or rollback moved the active harness version since it was built.
    Turns already streaming finish on the old agent; the checkpointer is shared, so chats carry on."""
    global _agent
    if _agent is None:
        return
    try:
        version, _ = current_harness()
    except RuntimeError as error:  # Boundary: a broken active file must not stop chats. Keep the agent we have.
        _log.error("harness not reloaded, staying on %r: %s", version_in_use(), error)
        return
    if version != version_in_use():
        _log.info("harness %r is now active (was %r): rebuilding the agent", version, version_in_use())
        _agent = _build_agent()


async def _paused(thread_id: str) -> list[dict[str, Any]]:
    """Every call the conversation is paused on, the ones held back as broken included, in order. Each
    carries the id its approval event had: the tool call's own, matched by name as _stream_once does."""
    if _agent is None:
        return []
    state = await _agent.aget_state({"configurable": {"thread_id": thread_id}})
    asked = next((m for m in reversed(state.values.get("messages", [])) if isinstance(m, AIMessage) and m.tool_calls), None)
    calls = [(c["id"] or "", c["name"]) for c in asked.tool_calls] if asked else []
    paused = []
    for interrupt in state.interrupts:
        for request in (interrupt.value or {}).get("action_requests", []):
            match = next((c for c in calls if c[1] == request["name"]), None)
            if match:
                calls.remove(match)
            paused.append({**request, "id": match[0] if match else f"approval-{interrupt.id}"})
    return paused


async def waiting(thread_id: str = MAIN_THREAD) -> list[Waiting]:
    """The calls waiting for the person's answer, in the order the answers go. Empty when nothing waits."""
    requests = await _paused(thread_id)
    reasons = _held_reasons.get(thread_id) or [""] * len(requests)
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "input": _as_text(r.get("args")),
            "type": "secret_request" if r["name"] == SECRET_TOOL else "approval",
        }
        for r, reason in zip(requests, reasons, strict=False)
        if not reason
    ]


async def answer_problem(thread_id: str, decisions: list[Decision], ids: list[str]) -> str | None:
    """Why an answer cannot be used, or None. From a second screen, or queued behind another turn, an answer
    can arrive after its question was answered or moved past, while a different one waits."""
    shown = [w["id"] for w in await waiting(thread_id)]
    if not shown:
        return "Nothing is waiting for an answer now."
    if shown != list(ids) or len(decisions) != len(ids):
        return "That answer was for a request that is no longer the one waiting. Look again at what is waiting now."
    return None


# What the agent reads for each call left unanswered when the person says something new instead.
MOVED_ON = "Not done: the person moved on without answering this request."
MOVED_ON_SAYING = MOVED_ON + " Instead they said:\n\n{message}"


async def _said(request: ChatRequest) -> AsyncIterator[Event]:
    """A new message. If calls are still waiting for an answer, it answers them all "no" and reaches the
    agent with the last one, so the conversation never sits on a question nobody will answer."""
    try:
        paused = await _paused(request.thread_id)
    except Exception as error:  # Boundary: the saved conversation could not be read. Say so.
        _log.exception("could not read the conversation %s", request.thread_id)
        yield {"type": "text", "text": failure_reply(error, [])}
        yield {"type": "error", "message": f"{type(error).__name__}: {error}", "detail": _cause_chain(error)}
        return
    _held_reasons.pop(request.thread_id, None)
    if paused:
        _trace(request.thread_id, {"type": "decisions", "decisions": ["reject"] * len(paused), "moved_on": True})
        reasons = [MOVED_ON] * (len(paused) - 1) + [MOVED_ON_SAYING.format(message=request.message)]
        graph_input: Any = resume_input(["reject"] * len(paused), reasons)
    else:
        graph_input = {"messages": [{"role": "user", "content": request.message}]}
    async for event in _stream(graph_input, request.thread_id):
        yield event


def run_turn(request: ChatRequest) -> AsyncIterator[Event]:
    """Stream one turn: text as it is written, each tool call and result, and any approval requests.
    A new message is where a newly promoted harness version takes over."""
    global _outside
    _outside = False
    _follow_harness()
    _trace_session(request.thread_id)
    _trace(request.thread_id, {"type": "user", "text": request.message, "source": request.source})
    return _traced(_said(request), request.thread_id)


# Whether the turns since the person last said something began with a note someone else wrote. Until
# they speak again, bypass mode answers no approval by itself.
_outside = False


def run_note(note: dict[str, Any], verdict: Verdict) -> AsyncIterator[Event]:
    """Stream a turn the gatekeeper woke the conversation for. Only start it when nothing waits for the
    person: like any new message, it would answer "no" to whatever does."""
    global _outside
    _outside = bool(note["outside"])
    message = note_message(note, verdict)
    _follow_harness()
    _trace_session(MAIN_THREAD)
    _trace(MAIN_THREAD, {"type": "user", "text": message, "source": "note", "note": note["id"], "verdict": verdict})
    return _traced(_said(ChatRequest(thread_id=MAIN_THREAD, message=message)), MAIN_THREAD)


def keep_note(note: dict[str, Any]) -> None:
    """Add a note to the noticed list in the agent's memory folder, where it can look it up later."""
    remember_note(settings.memory_dir, note)


def file_report(report: IssueReport) -> bool:
    """Write the user's report into the chat's trace, after the turn it is about. The agent never
    sees it: it is for the review step. False if traces are off or the write failed."""
    return _trace(report.thread_id, {"type": "report", "problem": report.problem.strip(), "wanted": report.wanted.strip()})


def resume_turn(request: ResumeRequest) -> AsyncIterator[Event]:
    """Continue a turn that paused for approval."""
    _trace(request.thread_id, {"type": "decisions", "decisions": list(request.decisions)})
    return _traced(_stream(_answer(request.thread_id, list(request.decisions)), request.thread_id), request.thread_id)


__all__ = [
    "keep_note",
    "run_note",
    "triage",
    "calendar_notes",
    "fetch_calendar",
    "fetch_mail",
    "mail_notes",
    "MAIN_THREAD",
    "Answer",
    "Say",
    "FeedEvent",
    "NOTICED_FILE",
    "Inbox",
    "Note",
    "NoteEvent",
    "Triage",
    "Verdict",
    "remember_note",
    "Waiting",
    "feed_read",
    "feed_write",
    "current_harness",
    "version_in_use",
    "Preferences",
    "read_preferences",
    "write_preferences",
    "folder_file",
    "ChatRequest",
    "Event",
    "ResumeRequest",
    "IssueReport",
    "file_report",
    "SecretEntry",
    "SecretFill",
    "SecretNew",
    "Settings",
    "connect_browser",
    "VaultError",
    "add_secret",
    "connect_linkedin",
    "calendar_connect_url",
    "connections",
    "drive_connect_url",
    "fill_secret",
    "forget_secret",
    "gmail_connect_url",
    "granola_connect_url",
    "harness_view",
    "linkedin_ready",
    "loaded_tools",
    "answer_problem",
    "resume_turn",
    "run_turn",
    "waiting",
    "secrets_saved",
    "settings",
    "shutdown",
    "startup",
]
