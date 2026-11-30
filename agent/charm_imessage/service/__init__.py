"""Layer 5: service. The rules of one texted turn. Imports: providers."""

import re

from ..providers import *  # noqa: F403
from ..providers import AgentCall, Inbound, new_thread, pending, set_pending, thread_id
from ..providers import __all__ as _providers

YES = {"yes", "y", "approve", "ok", "okay", "do it", "go", "👍"}
NO = {"no", "n", "reject", "cancel", "stop", "👎"}
NEW = {"/new", "/reset"}
MAX_PREVIEW = 300


def plain(text: str) -> str:
    """iMessage shows Markdown marks literally. Drop the common ones."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text, flags=re.S)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.M)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", text)
    return text.strip()


def _collect(events, thread: str) -> str:
    """Turn the agent's event stream into one text. Tool activity is left out."""
    parts: list[str] = [""]
    approvals: list[str] = []
    for event in events:
        kind = event.get("type")
        if kind == "text":
            parts[-1] += event.get("text", "")
        elif kind == "tool" and parts[-1]:
            parts.append("")  # Text written after a tool call is a new paragraph.
        elif kind == "approval":
            preview = str(event.get("input", ""))
            if len(preview) > MAX_PREVIEW:
                preview = preview[:MAX_PREVIEW] + "…"
            approvals.append(f"{event.get('name')}: {preview}")
        elif kind == "error":
            parts.append(f"Error: {event.get('message')}")
    set_pending(thread, len(approvals))
    body = [plain(part) for part in parts if part.strip()]
    if approvals:
        body.append("Needs your approval:\n" + "\n".join(approvals) + "\nReply yes or no.")
    return "\n\n".join(body) or "(no reply)"


def reply_to(inbound: Inbound, agent: AgentCall) -> str:
    """The text to send back for one inbound message."""
    word = inbound.text.strip().lower()
    if word in NEW:
        new_thread(inbound.sender)
        return "New conversation started."
    thread = thread_id(inbound.sender)
    waiting = pending(thread)
    if waiting:
        if word not in YES | NO:
            return "An action is waiting. Reply yes or no."
        decision = "approve" if word in YES else "reject"
        return _collect(agent("/resume", {"thread_id": thread, "decisions": [decision] * waiting}), thread)
    return _collect(agent("/chat", {"thread_id": thread, "message": inbound.text}), thread)


__all__ = [*_providers, "plain", "reply_to"]
