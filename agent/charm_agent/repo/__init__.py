"""Layer 3: repo. Stored data: conversation threads and the user's files folder. Imports: config."""

from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver

from ..config import ChatRequest, Decision, Event, IssueReport, ResumeRequest, SecretEntry, SecretFill, SecretKind, SecretNew, SessionRecord, Settings, settings
from .vault import vault_delete, vault_entries, vault_put, vault_redact, vault_value

# Threads live in memory and are lost when the server restarts.
checkpointer = InMemorySaver()


def files_dir() -> Path:
    """The one real folder the agent may read and write. Created on first use."""
    settings.files_dir.mkdir(parents=True, exist_ok=True)
    return settings.files_dir


__all__ = [
    "ChatRequest",
    "Decision",
    "Event",
    "ResumeRequest",
    "IssueReport",
    "SecretEntry",
    "SecretFill",
    "SecretKind",
    "SecretNew",
    "SessionRecord",
    "Settings",
    "checkpointer",
    "files_dir",
    "settings",
    "vault_delete",
    "vault_entries",
    "vault_put",
    "vault_redact",
    "vault_value",
]
