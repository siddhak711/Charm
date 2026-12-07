"""The parts of the agent a promoted harness version may change: tool prompts, skills and which
tools wait for approval. Also the agent's memory folder. Imports: providers.

A version folder (see charm_evals.repo.harness for the full layout) may hold:

    tools/<name>.md          replaces the built-in prompt for that tool group (vault, gmail, ...).
                             An empty file drops it.
    skills/<name>/SKILL.md   a skill, offered to the agent by name and read when it needs it.
    approvals.json           {"add": [tool names], "remove": [tool names]}: see approval_rules.

With no version in use (the self-improvement loop is off, or nothing was ever promoted) every
function here returns the built-in harness unchanged.
"""

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from deepagents import FilesystemPermission
from deepagents.backends import CompositeBackend, FilesystemBackend

from ..providers import (
    BROWSER_NEEDS_APPROVAL,
    CALENDAR_NEEDS_APPROVAL,
    DRIVE_NEEDS_APPROVAL,
    GMAIL_NEEDS_APPROVAL,
    LINKEDIN_NEEDS_APPROVAL,
    settings,
)
from .vault import SECRET_TOOL

_log = logging.getLogger("uvicorn.error")

# The tool groups whose prompt a version may replace, by file name under tools/.
TOOL_PROMPTS = ("time", "connect", "vault", "linkedin", "gmail", "drive", "calendar", "granola", "messages", "web", "documents", "browser")
# Where the version's skills appear in the agent's file system. Read-only.
SKILLS_ROUTE = "/charm-skills/"
# Where the agent's memory folder appears in its file system. Writable.
MEMORY_ROUTE = "/memory/"
# Where older conversation history and large tool results are kept, outside the user's files folder.
ARCHIVE_ROUTE = "/archive/"

# Built-in deepagents tools that also wait for the user.
BUILT_IN_NEEDS_APPROVAL = {"delete"}
# Tools of deepagents itself, which an approvals.json may also name.
DEEPAGENTS_TOOLS = {"ls", "read_file", "write_file", "edit_file", "glob", "grep", "write_todos", "task"}
# These always wait for the user, whatever a harness version says: anything that sends, spends,
# deletes or handles a secret. In practice every tool that waits today except approval_test.
LOCKED_APPROVALS = (
    {SECRET_TOOL}
    | BUILT_IN_NEEDS_APPROVAL
    | BROWSER_NEEDS_APPROVAL
    | CALENDAR_NEEDS_APPROVAL
    | DRIVE_NEEDS_APPROVAL
    | GMAIL_NEEDS_APPROVAL
    | LINKEDIN_NEEDS_APPROVAL
)


# The version the agent is built on. build_agent moves it, and nothing else.
_in_use = ""


def use_version(version: str) -> None:
    """Every function here reads this version until the next call. "" is the built-in harness."""
    global _in_use
    _in_use = version


def version_in_use() -> str:
    return _in_use


def _version() -> Path | None:
    if not _in_use:
        return None
    return settings.harness_dir / "versions" / _in_use


def tool_prompt(name: str, built_in: str) -> str:
    """The prompt for one tool group: the version's tools/<name>.md if it has one, else built_in.
    Built-in prompts start with a space so they run on from the one before; so does this."""
    if name not in TOOL_PROMPTS:
        raise ValueError(f"unknown tool prompt {name!r}")
    folder = _version()
    path = folder / "tools" / f"{name}.md" if folder else None
    if path is None or not path.is_file():
        return built_in
    text = path.read_text().strip()
    return f" {text}" if text else ""


def version_changes() -> dict[str, list[str]]:
    """What the harness version in use changes: the tool prompts it rewrites and the skills it adds."""
    folder = _version()
    if folder is None:
        return {"prompts": [], "skills": []}
    return {
        "prompts": sorted(p.stem for p in (folder / "tools").glob("*.md") if p.stem in TOOL_PROMPTS),
        "skills": sorted(p.parent.name for p in (folder / "skills").glob("*/SKILL.md")),
    }


@dataclass(frozen=True)
class HarnessParts:
    """What build_agent hands create_deep_agent for the version in use."""

    backend: Any
    skills: list[Any] = field(default_factory=list)
    permissions: list[FilesystemPermission] = field(default_factory=list)


def approval_rules(approval: set[str], known: set[str]) -> set[str]:
    """The tools that wait for the user, after the harness version's approvals.json is applied.

    approval: the built-in set. known: every tool name the agent has. The file is
    {"add": [names], "remove": [names]}. Adding makes a tool wait. Removing stops one waiting,
    but never one in LOCKED_APPROVALS. Names the agent does not have, and anything unreadable, are
    skipped with a log line: a bad file never stops the agent and never loosens a rule."""
    folder = _version()
    path = folder / "approvals.json" if folder else None
    if path is None or not path.is_file():
        return approval
    try:
        raw = json.loads(path.read_text())
        if not isinstance(raw, dict) or not {"add", "remove"} >= raw.keys():
            raise ValueError('expected {"add": [...], "remove": [...]}')
        lists = {key: raw.get(key, []) for key in ("add", "remove")}
        if not all(isinstance(v, list) and all(isinstance(n, str) for n in v) for v in lists.values()):
            raise ValueError("add and remove must be lists of tool names")
    except (OSError, ValueError) as error:  # Includes JSON errors.
        _log.warning("ignoring %s: %s", path, error)
        return approval
    result = set(approval)
    for name in lists["remove"]:
        if name in LOCKED_APPROVALS:
            _log.warning("approvals.json: %s always needs approval; not removed", name)
        elif name not in result:
            _log.warning("approvals.json: %s does not need approval; nothing to remove", name)
        else:
            result.discard(name)
    for name in lists["add"]:
        if name in known | DEEPAGENTS_TOOLS:
            result.add(name)
        else:
            _log.warning("approvals.json: no tool named %s; not added", name)
    return result


def harness_parts(files: Any) -> HarnessParts:
    """files: the backend for the user's files folder, which stays the default route. The memory
    folder is mounted beside it at MEMORY_ROUTE, writable, and the archive at ARCHIVE_ROUTE. The
    archive is where deepagents saves history it condenses and tool results too big to keep in the
    conversation, so neither lands in the user's files folder. With skills in the version, they are
    mounted at SKILLS_ROUTE too, and the agent may read them but never change them: a
    version is fixed once written, and only promote may make a new one."""
    settings.memory_dir.mkdir(parents=True, exist_ok=True)
    settings.archive_dir.mkdir(parents=True, exist_ok=True)
    routes: dict[str, Any] = {
        MEMORY_ROUTE: FilesystemBackend(root_dir=settings.memory_dir, virtual_mode=True),
        ARCHIVE_ROUTE: FilesystemBackend(root_dir=settings.archive_dir, virtual_mode=True),
    }
    folder = _version()
    skills = folder / "skills" if folder else None
    if skills is None or not any(skills.glob("*/SKILL.md")):
        return HarnessParts(backend=CompositeBackend(default=files, routes=routes, artifacts_root=ARCHIVE_ROUTE.rstrip("/")))
    routes[SKILLS_ROUTE] = FilesystemBackend(root_dir=skills, virtual_mode=True)
    return HarnessParts(
        backend=CompositeBackend(default=files, routes=routes, artifacts_root=ARCHIVE_ROUTE.rstrip("/")),
        skills=[(SKILLS_ROUTE, "Charm")],
        # Rules are checked in order and anything unmatched is allowed, so the files folder
        # keeps working as before.
        permissions=[FilesystemPermission(operations=["write"], paths=[f"{SKILLS_ROUTE}**"], mode="deny")],
    )


__all__ = [
    "ARCHIVE_ROUTE",
    "BUILT_IN_NEEDS_APPROVAL",
    "LOCKED_APPROVALS",
    "MEMORY_ROUTE",
    "SKILLS_ROUTE",
    "TOOL_PROMPTS",
    "HarnessParts",
    "approval_rules",
    "harness_parts",
    "tool_prompt",
    "use_version",
    "version_changes",
    "version_in_use",
]
