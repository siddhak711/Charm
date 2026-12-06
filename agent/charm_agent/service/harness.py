"""The parts of the agent a promoted harness version may change: tool prompts and skills.
Imports: providers.

A version folder (see charm_evals.repo.harness for the full layout) may hold:

    tools/<name>.md          replaces the built-in prompt for that tool group (vault, gmail, ...).
                             An empty file drops it.
    skills/<name>/SKILL.md   a skill, offered to the agent by name and read when it needs it.

With no version in use (the self-improvement loop is off, or nothing was ever promoted) every
function here returns the built-in harness unchanged.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from deepagents import FilesystemPermission
from deepagents.backends import CompositeBackend, FilesystemBackend

from ..providers import settings

# The tool groups whose prompt a version may replace, by file name under tools/.
TOOL_PROMPTS = ("time", "connect", "vault", "linkedin", "gmail", "drive", "calendar", "granola", "web", "documents", "browser")
# Where the version's skills appear in the agent's file system. Read-only.
SKILLS_ROUTE = "/charm-skills/"


def _version() -> Path | None:
    if not settings.harness_version:
        return None
    return settings.harness_dir / "versions" / settings.harness_version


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


@dataclass(frozen=True)
class HarnessParts:
    """What build_agent hands create_deep_agent for the version in use."""

    backend: Any
    skills: list[Any] = field(default_factory=list)
    permissions: list[FilesystemPermission] = field(default_factory=list)


def harness_parts(files: Any) -> HarnessParts:
    """files: the backend for the user's files folder. With skills in the version, they are
    mounted beside it at SKILLS_ROUTE, and the agent may read them but never change them: a
    version is fixed once written, and only promote may make a new one."""
    folder = _version()
    skills = folder / "skills" if folder else None
    if skills is None or not any(skills.glob("*/SKILL.md")):
        return HarnessParts(backend=files)
    mounted = FilesystemBackend(root_dir=skills, virtual_mode=True)
    return HarnessParts(
        backend=CompositeBackend(default=files, routes={SKILLS_ROUTE: mounted}),
        skills=[(SKILLS_ROUTE, "Charm")],
        # Rules are checked in order and anything unmatched is allowed, so the files folder
        # keeps working as before.
        permissions=[FilesystemPermission(operations=["write"], paths=[f"{SKILLS_ROUTE}**"], mode="deny")],
    )


__all__ = ["SKILLS_ROUTE", "TOOL_PROMPTS", "HarnessParts", "harness_parts", "tool_prompt"]
