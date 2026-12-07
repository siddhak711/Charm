"""Layer 5: service. The rules of one texted turn. Imports: providers."""

import re

from ..providers import *  # noqa: F403
from ..providers import AgentCall, Inbound, Waiting, asked, set_asked
from ..providers import __all__ as _providers

YES = {"yes", "y", "approve", "ok", "okay", "do it", "go", "👍"}
NO = {"no", "n", "reject", "cancel", "stop", "👎"}
MAX_PREVIEW = 300


def plain(text: str) -> str:
    """iMessage shows Markdown marks literally. Drop the common ones."""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text, flags=re.S)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.M)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", text)
    return text.strip()


def _preview(name: str, kind: str, detail: str) -> str:
    if kind == "secret_request":
        return f"{name}: a form to fill in on the Charm web page"
    return f"{name}: {detail[:MAX_PREVIEW] + '…' if len(detail) > MAX_PREVIEW else detail}"


def _ask(lines: list[str]) -> str:
    return "Needs your approval:\n" + "\n".join(lines) + "\nReply yes or no."


def _collect(events) -> str:
    """Turn the agent's event stream into one text. Tool activity is left out. The calls it asks about
    are the ones a yes or no answers next."""
    parts: list[str] = [""]
    approvals: list[str] = []
    ids: list[str] = []
    for event in events:
        kind = event.get("type")
        if kind == "text":
            parts[-1] += event.get("text", "")
        elif kind == "tool" and parts[-1]:
            parts.append("")  # Text written after a tool call is a new paragraph.
        elif kind in ("approval", "secret_request"):
            approvals.append(_preview(str(event.get("name")), kind, str(event.get("input", ""))))
            ids.append(str(event.get("id")))
        elif kind == "error":
            parts.append(f"Error: {event.get('message')}")
    set_asked(ids)
    body = [plain(part) for part in parts if part.strip()]
    if approvals:
        body.append(_ask(approvals))
    return "\n\n".join(body) or "(no reply)"


def reply_to(inbound: Inbound, agent: AgentCall, waiting: Waiting) -> str:
    """The text to send back for one inbound message. Texts and the web page are one conversation: an
    approval asked for on either can be answered on either. A yes or no only answers calls this person
    was texted about; anything else waiting is texted first."""
    word = inbound.text.strip().lower()
    waits = waiting()
    if waits:
        ids = [str(w.get("id")) for w in waits]
        if ids != asked():
            set_asked(ids)
            return _ask([_preview(str(w.get("name")), str(w.get("type")), str(w.get("input", ""))) for w in waits])
        if word not in YES | NO:
            return "An action is waiting. Reply yes or no."
        if word in YES and any(w.get("type") == "secret_request" for w in waits):
            if len(waits) == 1:
                return "A form is waiting on the Charm web page. Fill it in there, or reply no to skip it."
            # A no answers every call waiting: the form cannot be skipped by text on its own.
            return f"A form is waiting on the Charm web page, and other requests with it. Answer them there, or reply no to turn all {len(waits)} down."
        decision = "approve" if word in YES else "reject"
        return _collect(agent("/resume", {"decisions": [decision] * len(ids), "ids": ids}))
    return _collect(agent("/chat", {"message": inbound.text, "source": "imessage"}))


__all__ = [*_providers, "plain", "reply_to"]
