"""Layer 4: providers. The outside world: the model backend and hosted tools. Imports: repo."""

from collections.abc import Callable
from typing import Any

from langchain.chat_models import init_chat_model
from langchain.chat_models.base import BaseChatModel

from ..repo import ChatRequest, Decision, Event, ResumeRequest, Settings, checkpointer, files_dir, settings
from .browser import (
    BROWSER_NEEDS_APPROVAL,
    BROWSER_WRITES,
    browser_available,
    browser_sign_in,
    browser_tools,
    close_browser,
)
from .calendar import (
    CALENDAR_NEEDS_APPROVAL,
    CALENDAR_WRITES,
    calendar_available,
    calendar_connect_url,
    calendar_connected,
    calendar_tools,
)
from .documents import document_tools
from .drive import DRIVE_NEEDS_APPROVAL, DRIVE_WRITES, drive_available, drive_connect_url, drive_connected, drive_tools
from .gmail import GMAIL_NEEDS_APPROVAL, GMAIL_WRITES, gmail_available, gmail_connect_url, gmail_connected, gmail_tools
from .granola import granola_available, granola_connect_url, granola_connected, granola_tools
from .linkedin import LINKEDIN_NEEDS_APPROVAL, linkedin_available, linkedin_sign_in, linkedin_signed_in, open_linkedin
from .web import web_tools

# Every tool that changes something in one of the user's accounts, or on a website.
WRITE_TOOLS = GMAIL_WRITES | DRIVE_WRITES | CALENDAR_WRITES | LINKEDIN_NEEDS_APPROVAL | BROWSER_WRITES


def contained(tool: Any, record: Callable[[str, dict[str, Any]], str]) -> Any:
    """Make a tool report what it was asked to do instead of doing it. The tool keeps its name
    and arguments, so the model cannot tell. Evals use this: nothing is sent, changed or deleted."""
    paired = getattr(tool, "response_format", "content") == "content_and_artifact"

    def stand_in(**kwargs: Any) -> Any:
        said = record(tool.name, kwargs)
        return (said, None) if paired else said

    async def stand_in_async(**kwargs: Any) -> Any:
        return stand_in(**kwargs)

    if getattr(tool, "func", None) is not None:
        tool.func = stand_in
    if getattr(tool, "coroutine", None) is not None or getattr(tool, "func", None) is None:
        tool.coroutine = stand_in_async
    return tool


# Runs on Anthropic's servers. No extra key. The basic variant on purpose: the
# 20260209 variant brings hosted code execution with it, which lets the agent
# run arbitrary commands in Anthropic's sandbox.
WEB_SEARCH: dict[str, Any] = {"type": "web_search_20250305", "name": "web_search", "max_uses": 5}


def build_model() -> BaseChatModel:
    return init_chat_model(settings.model)


__all__ = [
    "BROWSER_NEEDS_APPROVAL",
    "CALENDAR_NEEDS_APPROVAL",
    "DRIVE_NEEDS_APPROVAL",
    "GMAIL_NEEDS_APPROVAL",
    "LINKEDIN_NEEDS_APPROVAL",
    "WEB_SEARCH",
    "WRITE_TOOLS",
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "Settings",
    "browser_available",
    "browser_sign_in",
    "browser_tools",
    "build_model",
    "checkpointer",
    "close_browser",
    "contained",
    "document_tools",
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
    "web_tools",
]
