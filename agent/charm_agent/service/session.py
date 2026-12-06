"""The state a conversation starts from, for its trace (version 2, see evals/TRACES.md).
Imports: providers."""

import functools
import subprocess
from pathlib import Path
from typing import Any

from ..providers import SessionRecord, session_clock, settings
from .harness import version_in_use

# All memory text in one record, at most this many bytes. Files that do not fit are left out and named.
MEMORY_CAP = 200_000

_tools: list[str] = []
_waits: list[str] = []
_prompt = ""


def note_tools(bound: list[Any], waits: set[str] | None = None, prompt: str = "") -> None:
    """Remember the agent just built: its tools (each a function, a tool object or a provider tool
    dict), the ones that wait for the user, and its instructions."""
    global _tools, _waits, _prompt
    names = (t.get("name") if isinstance(t, dict) else getattr(t, "name", None) or getattr(t, "__name__", None) for t in bound)
    _tools = sorted({n for n in names if isinstance(n, str)})
    _waits, _prompt = sorted(waits or ()), prompt


@functools.cache
def _git_sha() -> str | None:
    repo = Path(__file__).resolve().parents[3]
    try:
        done = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=3, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


def read_memory() -> tuple[dict[str, str], list[str]]:
    """(path relative to the memory folder -> text, paths left out for size). Text files only; hidden files skipped."""
    root = settings.memory_dir
    if not root.is_dir():
        return {}, []
    notes: dict[str, str] = {}
    left_out: list[str] = []
    total = 0
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if not path.is_file() or any(part.startswith(".") for part in name.split("/")):
            continue
        try:
            if total + path.stat().st_size > MEMORY_CAP:
                left_out.append(name)
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        notes[name] = text
        total += len(text.encode())
    return notes, left_out


def session_record() -> tuple[SessionRecord, list[str]]:
    """The conversation's starting state right now, and the memory paths that did not fit in it."""
    zone, started = session_clock()
    memory, left_out = read_memory()
    return {
        "schema": 2,
        "harness_version": version_in_use() or None,
        "model": settings.model,
        "git_sha": _git_sha(),
        "timezone": zone,
        "started_local": started,
        "tools": list(_tools),
        "memory": memory,
    }, left_out


def harness_view(version: dict[str, list[str]]) -> dict[str, Any]:
    """What the Harness tab shows: the agent as built now. version: what the harness version in
    use changes, and the file tools deepagents adds by itself."""
    record, left_out = session_record()
    return {
        "model": record["model"],
        "harness_version": record["harness_version"],
        "git_sha": record["git_sha"],
        "tools": record["tools"],
        "waits": list(_waits),
        "instructions": _prompt,
        "memory": record["memory"],
        "memory_left_out": left_out,
        **version,
    }


__all__ = ["MEMORY_CAP", "SessionRecord", "harness_view", "note_tools", "read_memory", "session_record"]
