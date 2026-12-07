"""Layer 3: repo. Stored data: conversation threads and the user's files folder. Imports: config."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from ..config import COMPACT_KEEP_TOKENS, COMPACT_TRIGGER_TOKENS, MEMORY_SAVE_TOKENS, TRUNCATE_ARGS_TOKENS, ChatRequest, Decision, Event, IssueReport, Preferences, ResumeRequest, SecretEntry, SecretFill, SecretKind, SecretNew, SessionRecord, Settings, current_harness, settings
from .preferences import read_preferences, write_preferences
from .vault import fits_site, site_family, site_host, vault_delete, vault_entries, vault_put, vault_redact, vault_value

# Threads that live in memory and are lost when the process ends. What evals, replays and tests use.
checkpointer = InMemorySaver()


@asynccontextmanager
async def open_state(path: Path) -> AsyncIterator[AsyncSqliteSaver]:
    """The saved conversations, open for as long as the caller stays inside. Threads, and approvals
    still waiting for the user, are in the file at `path`, so a restart finds them again."""
    path.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
        yield saver


def files_dir() -> Path:
    """The one real folder the agent may read and write. Created on first use."""
    settings.files_dir.mkdir(parents=True, exist_ok=True)
    return settings.files_dir


__all__ = [
    "COMPACT_KEEP_TOKENS",
    "COMPACT_TRIGGER_TOKENS",
    "MEMORY_SAVE_TOKENS",
    "TRUNCATE_ARGS_TOKENS",
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "IssueReport",
    "Preferences",
    "SecretEntry",
    "SecretFill",
    "SecretKind",
    "SecretNew",
    "SessionRecord",
    "Settings",
    "checkpointer",
    "current_harness",
    "files_dir",
    "open_state",
    "fits_site",
    "site_family",
    "site_host",
    "read_preferences",
    "write_preferences",
    "settings",
    "vault_delete",
    "vault_entries",
    "vault_put",
    "vault_redact",
    "vault_value",
]
