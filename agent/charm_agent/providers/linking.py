"""Tells the agent, on each new user message, which accounts the user has not linked yet.

Without it the agent only learns an account is missing when a tool fails, after it has already
started the task. With it, it can ask the user to connect before trying."""

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import HumanMessage

from . import _composio

# What the Connections menu calls each account, and the Composio toolkits it needs.
ACCOUNTS = {
    "Gmail": ["gmail"],
    "Drive": ["googledrive", "googledocs"],
    "Calendar": ["googlecalendar"],
    "Granola": ["granola_mcp"],
}
LINKABLE = tuple(ACCOUNTS)
MARKER = "[Accounts not linked yet:"
_FRESH_FOR = 30.0
_cache: tuple[float, list[str]] = (0.0, [])


def unlinked() -> list[str]:
    """Accounts the user has not linked, by their menu name. Empty without Composio or when it cannot be reached."""
    global _cache
    if not _composio.available():
        return []
    if time.monotonic() - _cache[0] < _FRESH_FOR:
        return _cache[1]
    toolkits = sorted({t for kits in ACCOUNTS.values() for t in kits})
    try:  # Boundary: Composio is an outside service. Not knowing must never block a turn.
        with ThreadPoolExecutor(len(toolkits)) as pool:
            linked = dict(zip(toolkits, pool.map(_composio.connected, toolkits)))
    except Exception:
        return []
    missing = [name for name, kits in ACCOUNTS.items() if not all(linked[k] for k in kits)]
    _cache = (time.monotonic(), missing)
    return missing


def note(missing: list[str]) -> str:
    return f"{MARKER} {', '.join(missing)}.]"


class NoteUnlinked(AgentMiddleware):
    """Ends each new user message with the accounts not linked yet, if any."""

    def before_agent(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        messages = state.get("messages") or []
        last = messages[-1] if messages else None
        if not isinstance(last, HumanMessage):
            return None
        content = last.content
        text = content if isinstance(content, str) else " ".join(b.get("text", "") for b in content if isinstance(b, dict))
        if MARKER in text:
            return None
        missing = unlinked()
        if not missing:
            return None
        line = note(missing)
        noted = f"{content}\n\n{line}" if isinstance(content, str) else [*content, {"type": "text", "text": line}]
        # Same id, so this replaces the message rather than adding a second one.
        return {"messages": [last.model_copy(update={"content": noted})]}

    async def abefore_agent(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        return self.before_agent(state, runtime)
