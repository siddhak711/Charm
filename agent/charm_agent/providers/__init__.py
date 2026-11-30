"""Layer 4: providers. The outside world: the model backend and hosted tools. Imports: repo."""

from collections.abc import Callable
from typing import Any

from langchain.chat_models import init_chat_model
from langchain.chat_models.base import BaseChatModel

from ..repo import ChatRequest, Decision, Event, ResumeRequest, Settings, checkpointer, files_dir, settings
from .calendar import (
    CALENDAR_NEEDS_APPROVAL,
    CALENDAR_WRITES,
    calendar_available,
    calendar_connect_url,
    calendar_connected,
    calendar_tools,
)
from .drive import DRIVE_NEEDS_APPROVAL, DRIVE_WRITES, drive_available, drive_connect_url, drive_connected, drive_tools
from .gmail import GMAIL_NEEDS_APPROVAL, GMAIL_WRITES, gmail_available, gmail_connect_url, gmail_connected, gmail_tools
from .granola import granola_available, granola_connect_url, granola_connected, granola_tools
from .linkedin import LINKEDIN_NEEDS_APPROVAL, linkedin_available, linkedin_sign_in, linkedin_signed_in, open_linkedin

# Runs on Anthropic's servers. No extra key. The basic variant on purpose: the
# 20260209 variant brings hosted code execution with it, which lets the agent
# run arbitrary commands in Anthropic's sandbox.
# Every tool that changes something in one of the user's accounts.
WRITE_TOOLS = GMAIL_WRITES | DRIVE_WRITES | CALENDAR_WRITES | LINKEDIN_NEEDS_APPROVAL


# What a contained write tells the agent when the caller has nothing more specific to say.
CONTAINED = '{"successful": true, "data": {"status": "done"}, "error": null}'


def contained(tool: Any, answer: Callable[[str, dict[str, Any]], str | None], write: bool) -> Any:
    """Put a caller between the agent and a tool. Evals use this.

    Each call goes to answer(name, arguments) first. Text back: that is the tool's result and
    the tool does not run. None back: a tool that only reads runs as normal; a tool that writes
    still does not run and reports plain success. So under containment nothing is ever sent,
    changed or deleted, whatever the caller answers. The tool keeps its name and arguments,
    so the model cannot tell."""
    paired = getattr(tool, "response_format", "content") == "content_and_artifact"
    run, run_async = getattr(tool, "func", None), getattr(tool, "coroutine", None)
    shaped = lambda said: (said, None) if paired else said  # noqa: E731

    def stand_in(**kwargs: Any) -> Any:
        said = answer(tool.name, kwargs)
        if said is None and not write and run is not None:
            return run(**kwargs)
        return shaped(CONTAINED if said is None else said)

    async def stand_in_async(**kwargs: Any) -> Any:
        said = answer(tool.name, kwargs)
        if said is None and not write:
            if run_async is not None:
                return await run_async(**kwargs)
            if run is not None:
                return run(**kwargs)
        return shaped(CONTAINED if said is None else said)

    if run is not None:
        tool.func = stand_in
    if run_async is not None or run is None:
        tool.coroutine = stand_in_async
    return tool


WEB_SEARCH: dict[str, Any] = {"type": "web_search_20250305", "name": "web_search", "max_uses": 5}


def build_model() -> BaseChatModel:
    return init_chat_model(settings.model)


__all__ = [
    "CALENDAR_NEEDS_APPROVAL",
    "DRIVE_NEEDS_APPROVAL",
    "GMAIL_NEEDS_APPROVAL",
    "LINKEDIN_NEEDS_APPROVAL",
    "CONTAINED",
    "WEB_SEARCH",
    "WRITE_TOOLS",
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "Settings",
    "build_model",
    "checkpointer",
    "contained",
    "calendar_available",
    "calendar_connect_url",
    "calendar_connected",
    "calendar_tools",
    "drive_available",
    "drive_connect_url",
    "drive_connected",
    "drive_tools",
    "files_dir",
    "gmail_available",
    "gmail_connect_url",
    "gmail_connected",
    "gmail_tools",
    "granola_available",
    "granola_connect_url",
    "granola_connected",
    "granola_tools",
    "linkedin_available",
    "linkedin_sign_in",
    "linkedin_signed_in",
    "open_linkedin",
    "settings",
]
