"""Layer 4: providers. The outside world: the model backend and hosted tools. Imports: repo."""

from collections.abc import Callable
from typing import Any

from langchain.chat_models import init_chat_model
from langchain.chat_models.base import BaseChatModel

from ..repo import (
    COMPACT_KEEP_TOKENS,
    COMPACT_TRIGGER_TOKENS,
    TRUNCATE_ARGS_TOKENS,
    ChatRequest,
    Decision,
    Event,
    ResumeRequest,
    IssueReport,
    Preferences,
    SecretEntry,
    SecretFill,
    SecretKind,
    SecretNew,
    SessionRecord,
    Settings,
    checkpointer,
    current_harness,
    files_dir,
    fits_site,
    open_state,
    read_preferences,
    site_host,
    settings,
    vault_delete,
    vault_entries,
    vault_put,
    vault_redact,
    vault_value,
    write_preferences,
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
    Waiting,
    feed_read,
    feed_write
)
from .browser import (
    BROWSER_NEEDS_APPROVAL,
    BROWSER_WRITES,
    browser_available,
    browser_fill_tool,
    browser_confirm_problem,
    browser_page_url,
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
from ._files import folder_file
from ._page import hard_stop, is_coursework
from .decisions import ask_json, decide
from .clock import StampTurns, clock_text, session_clock
from .compaction import SAVE_NOTE, NotesAsked, recording, with_save_note
from .documents import document_tools, pdf_text
from .drive import DRIVE_NEEDS_APPROVAL, DRIVE_WRITES, drive_available, drive_connect_url, drive_connected, drive_tools
from .brightspace import fetch_calendar
from .gmail import GMAIL_NEEDS_APPROVAL, GMAIL_WRITES, fetch_mail, gmail_available, gmail_connect_url, gmail_connected, gmail_tools
from .granola import granola_available, granola_connect_url, granola_connected, granola_tools
from .linking import LINKABLE, NoteUnlinked
from .openrouter import OpenRouterModel
from .redact import RedactSecrets
from .repeats import NoteRepeats
from .linkedin import LINKEDIN_NEEDS_APPROVAL, linkedin_available, linkedin_sign_in, linkedin_signed_in, open_linkedin
from .web import WEB_SEARCH, search_tools, web_tools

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


MODEL_TIMEOUT_MS = 600_000


def build_model() -> BaseChatModel:
    """The configured model: anthropic:<model>, or openrouter:<vendor>/<model> for anything OpenRouter serves."""
    if settings.model.startswith("openrouter:"):
        # OpenRouter holds back the cost of the longest possible reply from its own credit before each
        # request, even when your own provider key pays. Uncapped, a Claude reply can need more than
        # the balance holds and every request is refused, so cap it.
        # The client's own default allows 5 seconds of silence per read: long work needs a real limit.
        return OpenRouterModel(model=settings.model.removeprefix("openrouter:"), max_tokens=16000, timeout=MODEL_TIMEOUT_MS)
    return init_chat_model(settings.model)


__all__ = [
    "MAIN_THREAD",
    "Answer",
    "Say",
    "FeedEvent",
    "ask_json",
    "decide",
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
    "COMPACT_KEEP_TOKENS",
    "COMPACT_TRIGGER_TOKENS",
    "TRUNCATE_ARGS_TOKENS",
    "SAVE_NOTE",
    "NotesAsked",
    "recording",
    "with_save_note",
    "BROWSER_NEEDS_APPROVAL",
    "CALENDAR_NEEDS_APPROVAL",
    "DRIVE_NEEDS_APPROVAL",
    "GMAIL_NEEDS_APPROVAL",
    "LINKEDIN_NEEDS_APPROVAL",
    "NoteRepeats",
    "RedactSecrets",
    "LINKABLE",
    "NoteUnlinked",
    "StampTurns",
    "WEB_SEARCH",
    "WRITE_TOOLS",
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "IssueReport",
    "Preferences",
    "read_preferences",
    "write_preferences",
    "browser_confirm_problem",
    "browser_page_url",
    "fits_site",
    "site_host",
    "hard_stop",
    "is_coursework",
    "SecretEntry",
    "SecretFill",
    "SecretKind",
    "SecretNew",
    "SessionRecord",
    "Settings",
    "browser_available",
    "browser_fill_tool",
    "browser_sign_in",
    "browser_tools",
    "build_model",
    "checkpointer",
    "current_harness",
    "open_state",
    "clock_text",
    "session_clock",
    "close_browser",
    "contained",
    "document_tools",
    "pdf_text",
    "calendar_available",
    "calendar_connect_url",
    "calendar_connected",
    "calendar_tools",
    "drive_available",
    "drive_connect_url",
    "drive_connected",
    "drive_tools",
    "files_dir",
    "folder_file",
    "fetch_calendar",
    "fetch_mail",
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
    "search_tools",
    "settings",
    "web_tools",
    "vault_delete",
    "vault_entries",
    "vault_put",
    "vault_value",
]
