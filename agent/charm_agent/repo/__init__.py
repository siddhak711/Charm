"""Layer 3: repo. Stored data: conversation threads and the user's files folder. Imports: config."""

import fcntl
import json
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from ..config import COMPACT_KEEP_TOKENS, COMPACT_TRIGGER_TOKENS, TRUNCATE_ARGS_TOKENS, ChatRequest, Decision, Event, IssueReport, Preferences, ResumeRequest, SecretEntry, SecretFill, SecretKind, SecretNew, SessionRecord, Settings, current_harness, settings, MAIN_THREAD, Answer, Say, FeedEvent, Waiting, Note, NoteEvent, Triage, Verdict
from .inbox import NOTICED_FILE, Inbox, remember_note
from .preferences import read_preferences, write_preferences
from .vault import fits_site, site_family, site_host, vault_delete, vault_entries, vault_put, vault_redact, vault_value

# Threads that live in memory and are lost when the process ends. What evals, replays and tests use.
checkpointer = InMemorySaver()


@contextmanager
def _sole_owner(lock: Path) -> Iterator[None]:
    """One process at a time owns the saved conversation. A second agent server on the same file would
    write its turns into the same conversation at the same time as the first."""
    with lock.open("a+") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.seek(0)
            owner = handle.read().strip() or "unknown"
            raise RuntimeError(
                f"Another Charm agent (process {owner}) already has the conversation in {lock.parent} open. "
                "Stop it first, or point this one at another CHARM_STATE_DB."
            ) from None
        handle.truncate(0)
        handle.write(str(os.getpid()))
        handle.flush()
        yield  # Closing the file lets go of the lock.


@asynccontextmanager
async def open_state(path: Path) -> AsyncIterator[AsyncSqliteSaver]:
    """The saved conversations, open for as long as the caller stays inside. Threads, and approvals
    still waiting for the user, are in the file at `path`, so a restart finds them again. Raises
    RuntimeError while another process has them open."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _sole_owner(path.with_name(path.name + ".lock")):
        async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
            yield saver


def feed_read(path: Path) -> list[dict[str, Any]]:
    """Every feed line saved so far, in order. A last line a crash cut short is dropped, and the file
    is ended cleanly so the next line written starts on its own."""
    if not path.is_file():
        return []
    raw = path.read_bytes()
    if raw and not raw.endswith(b"\n"):
        with path.open("ab") as file:
            file.write(b"\n")
    events: list[dict[str, Any]] = []
    for line in raw.decode("utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def feed_write(path: Path, event: dict[str, Any]) -> None:
    """Add one line to the feed. A vault form's token is a one-time credential and never reaches the disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps({k: v for k, v in event.items() if k != "token"}, ensure_ascii=False) + "\n")


def files_dir() -> Path:
    """The one real folder the agent may read and write. Created on first use."""
    settings.files_dir.mkdir(parents=True, exist_ok=True)
    return settings.files_dir


__all__ = [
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
    "COMPACT_KEEP_TOKENS",
    "COMPACT_TRIGGER_TOKENS",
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
