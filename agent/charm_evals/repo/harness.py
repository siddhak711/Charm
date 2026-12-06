"""Stored data for replay and promote: the versioned harness, the agent's memory, scenarios,
and one folder per replay. Imports: config.

The harness folder, shared with the agent (charm_agent.config reads it):

    active                 the version the agent runs, one line
    versions/<v>/          that version's files, never changed once written:
                           prompt.md, tools/<group>.md, skills/<name>/SKILL.md, approvals.json
    meta/<v>.json          where it came from: parent, patch, replay, memory it wrote
    log.jsonl              every promote and rollback, appended
    ratchet.json           scenario ids every later change must keep passing

Memory is different: the agent writes it while it runs, so it cannot be a frozen version.
Promote changes a memory file only if it still holds what the replay saw (compare-and-swap),
and records every change it makes in <memory>/.journal.jsonl so rollback can undo exactly that.
"""

import fcntl
import hashlib
import json
import os
import re
import shutil
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import EvalError, HarnessPatch, settings

JOURNAL = ".journal.jsonl"
# Tool groups must match TOOL_PROMPTS in charm_agent/service/harness.py. Skill names follow the
# Agent Skills rules: lowercase letters, digits and hyphens, at most 64.
_TOOLS = "time|connect|linkedin|gmail|drive|calendar|granola|web|documents|browser"
_VERSION_PATH = re.compile(rf"^(prompt\.md|approvals\.json|tools/({_TOOLS})\.md|skills/[a-z0-9][a-z0-9-]{{0,63}}/SKILL\.md)$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _atomic_write(path: Path, text: str) -> None:
    """A reader sees the old text or the new, never half of either."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}")
    temporary.write_text(text)
    os.replace(temporary, path)


def _append(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as file:
        file.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _inside(root: Path, relative: str) -> Path:
    target = (root / relative).resolve()
    if not target.is_relative_to(root.resolve()) or target == root.resolve():
        raise EvalError(f"path {relative!r} would land outside {root}")
    return target


@contextmanager
def _locked() -> Iterator[None]:
    """One writer at a time across processes: two promotes must not both see the same active
    version and both move it."""
    root = settings.harness_dir
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


# --- versions -------------------------------------------------------------------------------


def active_version() -> str | None:
    path = settings.harness_dir / "active"
    return path.read_text().strip() or None if path.is_file() else None


def list_versions() -> list[str]:
    folder = settings.harness_dir / "versions"
    names = [p.name for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")] if folder.is_dir() else []
    return sorted(names, key=lambda name: int(name[1:]) if name[1:].isdigit() else -1)


def version_info(version: str) -> dict[str, Any]:
    path = settings.harness_dir / "meta" / f"{version}.json"
    if not path.is_file():
        raise EvalError(f"no harness version {version!r} (see: harness list)")
    return json.loads(path.read_text())


def read_version(version: str) -> dict[str, str]:
    """path -> text of every file in a version."""
    folder = settings.harness_dir / "versions" / version
    if not folder.is_dir():
        raise EvalError(f"no harness version {version!r} (see: harness list)")
    return {p.relative_to(folder).as_posix(): p.read_text() for p in sorted(folder.rglob("*")) if p.is_file()}


def create_version(parent: str | None, writes: dict[str, str | None], info: dict[str, Any]) -> str:
    """A new version: the parent's files with these written over them (None deletes). It is not
    made active; set_active does that. Returns its name, v<n>."""
    for path in writes:
        if not _VERSION_PATH.match(path):
            raise EvalError(f"{path!r} is not a harness file (prompt.md, approvals.json, tools/<group>.md, skills/<name>/SKILL.md)")
    with _locked():
        files = read_version(parent) if parent else {}
        for path, text in writes.items():
            if text is None:
                files.pop(path, None)
            else:
                files[path] = text
        numbers = [int(v[1:]) for v in list_versions() if v[1:].isdigit()]
        version = f"v{max(numbers) + 1 if numbers else 0}"
        staging = settings.harness_dir / "versions" / f".{version}.{uuid.uuid4().hex}"
        for path, text in files.items():
            target = _inside(staging, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        staging.mkdir(parents=True, exist_ok=True)
        os.replace(staging, settings.harness_dir / "versions" / version)
        _atomic_write(
            settings.harness_dir / "meta" / f"{version}.json",
            json.dumps({"version": version, "parent": parent, "created_at": _now(), **info}, indent=2, ensure_ascii=False) + "\n",
        )
    return version


def set_active(version: str, expected: str | None) -> None:
    """Make version the one the agent runs, only if the active one is still expected. Anything
    else means another change landed since this one was tested, and it must be tested again."""
    with _locked():
        current = active_version()
        if current != expected:
            raise EvalError(f"the active harness is {current!r}, not {expected!r}: another change landed first. Replay again on top of it.")
        if not (settings.harness_dir / "versions" / version).is_dir():
            raise EvalError(f"no harness version {version!r}")
        _atomic_write(settings.harness_dir / "active", version + "\n")


def append_log(entry: dict[str, Any]) -> None:
    _append(settings.harness_dir / "log.jsonl", {"at": _now(), **entry})


def read_log() -> list[dict[str, Any]]:
    path = settings.harness_dir / "log.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.is_file() else []


def read_ratchet() -> list[str]:
    path = settings.harness_dir / "ratchet.json"
    return json.loads(path.read_text()) if path.is_file() else []


def add_ratchet(ids: list[str]) -> None:
    with _locked():
        _atomic_write(settings.harness_dir / "ratchet.json", json.dumps(sorted({*read_ratchet(), *ids}), indent=2) + "\n")


# --- memory ---------------------------------------------------------------------------------


def read_memory() -> dict[str, str]:
    root = settings.memory_dir
    if not root.is_dir():
        return {}
    return {
        p.relative_to(root).as_posix(): p.read_text()
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name != JOURNAL and not p.name.startswith(".")
    }


def memory_hash(path: str) -> str | None:
    target = _inside(settings.memory_dir, path)
    return _sha(target.read_text()) if target.is_file() else None


def apply_memory(writes: dict[str, str | None], expected: dict[str, str | None], actor: str) -> dict[str, str | None]:
    """Write memory files, but only if each still has the sha256 in expected (None: absent).
    All or nothing. Returns what each file held before, for rollback."""
    with _locked():
        moved = [p for p, sha in expected.items() if memory_hash(p) != sha]
        if moved:
            raise EvalError(f"memory changed since the replay: {', '.join(sorted(moved))}. Replay again on the current memory.")
        before: dict[str, str | None] = {}
        for path, text in writes.items():
            target = _inside(settings.memory_dir, path)
            before[path] = target.read_text() if target.is_file() else None
            if text is None:
                target.unlink(missing_ok=True)
            else:
                _atomic_write(target, text)
            _append(
                settings.memory_dir / JOURNAL,
                {
                    "at": _now(),
                    "actor": actor,
                    "path": path,
                    "before": None if before[path] is None else _sha(before[path]),
                    "after": None if text is None else _sha(text),
                },
            )
    return before


# --- patches and scenarios ------------------------------------------------------------------


def read_patch(path: Path) -> HarnessPatch:
    """A patch file from propose: {"id", "base_version", "writes": {path: text or null},
    "memory_base": {path: sha256 or null}, "rationale", "origin": [scenario id]}."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise EvalError(f"cannot read patch {path}: {error}") from None
    known = {"id", "base_version", "writes", "memory_base", "rationale", "origin"}
    if not isinstance(raw, dict) or set(raw) - known or not isinstance(raw.get("id"), str) or not isinstance(raw.get("writes"), dict):
        raise EvalError(f'{path}: a patch is {{"id", "base_version", "writes", "memory_base", "rationale", "origin"}}')
    writes = raw["writes"]
    if not writes or not all(isinstance(k, str) and (v is None or isinstance(v, str)) for k, v in writes.items()):
        raise EvalError(f'{path}: "writes" must map paths to their new text, or null to delete')
    for name in writes:
        if name.startswith("memory/"):
            if ".." in name.split("/") or name == "memory/":
                raise EvalError(f"{path}: memory path {name!r} must stay inside the memory folder")
        elif not _VERSION_PATH.match(name):
            raise EvalError(f"{path}: {name!r} is not a harness file or a memory/ path")
    base = raw.get("memory_base", {})
    if not isinstance(base, dict) or not all(isinstance(k, str) and (v is None or isinstance(v, str)) for k, v in base.items()):
        raise EvalError(f'{path}: "memory_base" must map memory paths to a sha256, or null for a file that did not exist')
    origin = raw.get("origin", [])
    if not isinstance(origin, list) or not all(isinstance(o, str) for o in origin):
        raise EvalError(f'{path}: "origin" must be a list of scenario ids')
    return HarnessPatch(
        id=raw["id"],
        base_version=str(raw.get("base_version") or ""),
        writes=tuple(writes.items()),
        memory_base=tuple(base.items()),
        rationale=str(raw.get("rationale", "")),
        origin=tuple(origin),
    )


def scenario_lines() -> dict[str, dict[str, Any]]:
    """Every task in the scenario files and regression suites, by id: its raw line (so a replay
    suite can be written from them), its sha256, its tags, and whether it is a regression task.
    Regression suites take part in every replay: a change must not break what already works."""
    found: dict[str, dict[str, Any]] = {}
    sources = sorted(settings.scenarios_dir.glob("*.jsonl")) if settings.scenarios_dir.is_dir() else []
    sources += sorted(settings.suites_dir.glob("*.jsonl")) if settings.suites_dir.is_dir() else []
    for path in sources:
        kind = "capability"
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if not line.strip():
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError:
                raise EvalError(f"{path.name}:{number}: not valid JSON") from None
            if isinstance(raw, dict) and set(raw) == {"suite"}:
                kind = (raw["suite"] or {}).get("kind", kind)
                continue
            is_scenario = path.parent == settings.scenarios_dir
            if not is_scenario and kind != "regression":
                continue  # Capability suites measure progress; they are not part of the gate.
            task_id = raw.get("id")
            if task_id in found:
                raise EvalError(f"{path.name}:{number}: task id {task_id!r} is also in {found[task_id]['file']}")
            found[task_id] = {
                "line": line,
                "sha": _sha(line),
                "tags": list(raw.get("tags", [])),
                "regression": kind == "regression",
                "file": path.name,
            }
    return found


# --- replay folders and the baseline cache --------------------------------------------------


def replay_folder(replay_id: str) -> Path:
    folder = settings.replays_dir / replay_id
    if not folder.is_dir():
        raise EvalError(f"no replay {replay_id!r} in {settings.replays_dir}")
    return folder


def create_replay(kind: str, label: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    replay_id = "-".join(filter(None, [stamp, kind, re.sub(r"[^A-Za-z0-9_.-]+", "-", label)[:40], uuid.uuid4().hex[:4]]))
    (settings.replays_dir / replay_id).mkdir(parents=True)
    return replay_id


def write_replay(replay_id: str, report: dict[str, Any]) -> None:
    _atomic_write(replay_folder(replay_id) / "report.json", json.dumps(report, indent=2, ensure_ascii=False) + "\n")


def read_replay(replay_id: str) -> dict[str, Any]:
    path = replay_folder(replay_id) / "report.json"
    if not path.is_file():
        raise EvalError(f"replay {replay_id!r} has no report: it did not finish")
    return json.loads(path.read_text())


def list_replays() -> list[str]:
    folder = settings.replays_dir
    return sorted(p.name for p in folder.iterdir() if (p / "report.json").is_file()) if folder.is_dir() else []


def _cache() -> Path:
    return settings.replays_dir / "baseline-cache.jsonl"


def baseline_runs(key: dict[str, str], shas: list[str]) -> dict[str, str]:
    """task sha -> the run that already holds baseline trials for it under the same harness
    version, model and commit. Any of those changing makes the old trials worthless."""
    hits: dict[str, str] = {}
    if _cache().is_file():
        for line in _cache().read_text().splitlines():
            entry = json.loads(line)
            if all(entry.get(k) == v for k, v in key.items()) and entry["task_sha"] in shas:
                hits[entry["task_sha"]] = entry["run_id"]
    return hits


def remember_baseline(key: dict[str, str], shas: list[str], run_id: str) -> None:
    for sha in shas:
        _append(_cache(), {**key, "task_sha": sha, "run_id": run_id})


__all__ = [
    "JOURNAL",
    "active_version",
    "add_ratchet",
    "append_log",
    "apply_memory",
    "baseline_runs",
    "create_replay",
    "create_version",
    "list_replays",
    "list_versions",
    "memory_hash",
    "read_log",
    "read_memory",
    "read_patch",
    "read_ratchet",
    "read_replay",
    "read_version",
    "remember_baseline",
    "replay_folder",
    "scenario_lines",
    "set_active",
    "version_info",
    "write_replay",
]
