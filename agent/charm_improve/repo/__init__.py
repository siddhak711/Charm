"""Layer 3: repo. Stored data: traces on disk, and the loop's own issues and proposals. Imports: config.

Live traces are one JSONL file per conversation, one event per line, as the agent's runtime
writes them. Eval traces are the trials in each run folder's trials.jsonl.
"""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..config import *  # noqa: F403
from ..config import ImproveError, Issue, Step, Trace, Turn, settings
from ..config import __all__ as _config


def _rows(data: bytes) -> list[tuple[int, dict[str, Any]]]:
    """Each JSON object line with the byte offset it starts at."""
    rows = []
    offset = 0
    for line in data.splitlines(keepends=True):
        try:
            row = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            row = None  # A line cut short by a crash.
        if isinstance(row, dict):
            rows.append((offset, row))
        offset += len(line)
    return rows


def live_trace(path: Path, seen: int = 0) -> Trace:
    """Turn a live conversation's event log into turns and steps. seen is how many bytes of the
    log were reviewed before: turns that end before it are context, the rest are new.

    A last turn still waiting for the user's answer is left out, and the version stops where
    it starts. It is read whole once it goes on, so no turn is reviewed in two halves."""
    data = path.read_bytes()
    # A last line still being written is left for the next read.
    data = data[: data.rfind(b"\n") + 1]
    if seen > len(data):
        seen = 0  # Not the log that was read before.
    turns: list[Turn] = []
    starts: list[int] = []  # Where each turn begins in the log.
    new_from: int | None = None
    by_id: dict[str, Step] = {}
    unanswered: list[Step] = []
    for offset, row in _rows(data):
        kind = row.get("type")
        if kind == "session":
            continue  # The agent's starting state, written at the start and sometimes again mid-thread. Not a turn.
        # A report gets a turn of its own, after the turn it is about, so a report filed once
        # that turn was reviewed is read with it as context instead of reviewing it again. While
        # an approval waits, it stays in that turn, and the turn is read even before the answer
        # comes: the user may never answer, and the report must still be read.
        if kind == "report" and turns and not unanswered:
            turns.append({"user": "", "steps": []})
            starts.append(offset)
        elif kind == "user" or not turns:
            turns.append({"user": str(row.get("text", "")) if kind == "user" else "", "steps": []})
            starts.append(offset)
            unanswered = []  # A new message leaves an earlier pause behind.
        if new_from is None and offset >= seen:
            new_from = len(turns) - 1
        if kind == "user":
            continue
        steps = turns[-1]["steps"]
        if kind == "text":
            steps.append({"kind": "text", "text": str(row.get("text", ""))})
        elif kind == "tool":
            call_id = str(row.get("id", ""))
            sent = by_id.get(call_id) if call_id else None
            if sent is not None:
                # The runtime sends a call twice: a paused one again when its turn resumes, a
                # web search again once its query is known. It is still one call.
                sent["input"] = str(row.get("input", "")) or sent["input"]
                continue
            step: Step = {"kind": "tool", "id": call_id, "name": str(row.get("name", "")), "input": str(row.get("input", "")), "output": None}
            by_id[call_id] = step
            steps.append(step)
        elif kind == "tool_result":
            step = by_id.get(str(row.get("id", "")))
            if step is not None:
                step["output"] = str(row.get("output", ""))
            else:
                steps.append({"kind": "tool", "id": str(row.get("id", "")), "name": "?", "input": "", "output": str(row.get("output", ""))})
        elif kind in ("approval", "secret_request"):
            step = {"kind": "approval", "name": str(row.get("name", "")), "input": str(row.get("input", "")), "decision": ""}
            unanswered.append(step)
            steps.append(step)
        elif kind == "decisions":
            for step, decision in zip(unanswered, row.get("decisions", [])):
                step["decision"] = str(decision)
            unanswered = []
        elif kind == "error":
            steps.append({"kind": "error", "text": str(row.get("message", ""))})
        elif kind == "report":
            steps.append({"kind": "report", "problem": str(row.get("problem", "")), "wanted": str(row.get("wanted", ""))})
    read = len(data)
    if unanswered and not any(step.get("kind") == "report" for step in turns[-1]["steps"]):
        turns.pop()
        read = starts[-1]
    return {
        "id": f"live:{path.stem}",
        "source": "live",
        "version": str(read),
        "turns": turns,
        "new_from": len(turns) if new_from is None else min(new_from, len(turns)),
        "notes": [],
    }


def live_traces(reviewed: dict[str, str] | None = None) -> list[Trace]:
    """Every live chat. reviewed is trace id -> the version read before, to tell new turns from old."""
    if settings.traces_dir is None or not settings.traces_dir.is_dir():
        return []
    read = reviewed or {}
    return [
        live_trace(path, int(seen) if (seen := read.get(f"live:{path.stem}", "")).isdigit() else 0)
        for path in sorted(settings.traces_dir.glob("*.jsonl"))
    ]


def eval_traces() -> list[Trace]:
    """Every finished trial of every eval run. Errored trials were never scored and are skipped."""
    traces: list[Trace] = []
    if not settings.eval_runs_dir.is_dir():
        return traces
    for path in sorted(settings.eval_runs_dir.glob("*/trials.jsonl")):
        run = path.parent.name
        for _, trial in _rows(path.read_bytes()):
            if trial.get("status") == "error":
                continue
            failed = [c for c in trial.get("checks", []) if not c.get("passed")]
            notes = [f"Eval task {trial.get('task_id')}: {trial.get('status')}"]
            notes += [f"Failed check {c.get('type')}: {c.get('detail', '')}" for c in failed]
            turns: list[Turn] = []
            for turn in trial.get("turns", []):
                steps: list[Step] = []
                for raw in turn.get("steps", []):
                    if raw.get("kind") in ("text", "tool", "approval"):
                        steps.append(dict(raw))  # type: ignore[arg-type]
                turns.append({"user": str(turn.get("user", "")), "steps": steps})
            traces.append(
                {
                    "id": f"eval:{run}:{trial.get('task_id')}:{trial.get('trial')}",
                    "source": "eval",
                    "version": "1",
                    "turns": turns,
                    "new_from": 0,
                    "notes": notes,
                }
            )
    return traces


def _load(name: str, empty: Any) -> Any:
    path = settings.out_dir / name
    if not path.exists():
        return empty
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ImproveError(f"{path} is not valid JSON: {error}") from None


def _save(name: str, data: Any) -> Path:
    path = settings.out_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def issues_path() -> Path:
    return settings.out_dir / "issues.json"


def load_issues() -> list[Issue]:
    return _load("issues.json", [])


def save_issues(issues: list[Issue]) -> Path:
    return _save("issues.json", issues)


def load_reviewed() -> dict[str, str]:
    """Trace id -> the version that was read."""
    return _load("reviewed.json", {})


def save_reviewed(reviewed: dict[str, str]) -> Path:
    return _save("reviewed.json", reviewed)


def save_issue(issue: Issue) -> Path:
    """Replace one issue in issues.json, keeping the rest as they are."""
    issues = [issue if i["id"] == issue["id"] else i for i in load_issues()]
    return save_issues(issues)


def _proposal_path(issue_id: str, attempt: int, suffix: str) -> Path:
    return settings.out_dir / "proposals" / f"{issue_id}-{attempt}{suffix}"


def save_proposal(issue_id: str, attempt: int, text: str) -> Path:
    """The proposal for people to read."""
    path = _proposal_path(issue_id, attempt, ".md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def save_change(issue_id: str, attempt: int, change: dict[str, Any]) -> Path:
    """The change file the evals command line replays."""
    path = _proposal_path(issue_id, attempt, ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(change, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def save_report(issue_id: str, attempt: int, report: dict[str, Any]) -> Path:
    """The gate's report on an attempt, kept next to it so the next attempt can learn from it."""
    path = _proposal_path(issue_id, attempt, ".report.json")
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def read_json(path: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ImproveError(f"cannot read {path}: {error}") from None
    if not isinstance(data, dict):
        raise ImproveError(f"{path} is not a JSON object")
    return data


def next_attempt(issue_id: str) -> int:
    """One more than the highest attempt already written for this issue."""
    found = [int(m.group(1)) for p in (settings.out_dir / "proposals").glob(f"{issue_id}-*.json") if (m := re.fullmatch(rf"{re.escape(issue_id)}-(\d+)\.json", p.name))]
    return max(found, default=0) + 1


def active_harness() -> tuple[str | None, dict[str, str]]:
    """The active harness version and its files (path inside the version -> text). No version
    is active until the evals command line sets one up."""
    root = settings.harness_store
    try:
        version = (root / "active").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None, {}
    folder = root / "versions" / version
    files = {str(p.relative_to(folder)): p.read_text(encoding="utf-8") for p in sorted(folder.rglob("*")) if p.is_file()} if folder.is_dir() else {}
    return version or None, files


def harness_history() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Every harness version's metadata, oldest first, and the store's log of what happened to it
    (init, promote, rollback). Both empty until the evals command line sets the store up."""
    meta = sorted((settings.harness_store / "meta").glob("*.json"))
    versions = [row for path in meta if isinstance(row := json.loads(path.read_text(encoding="utf-8")), dict)]
    versions.sort(key=lambda v: str(v.get("created_at", "")))
    log = settings.harness_store / "log.jsonl"
    return versions, [row for _, row in _rows(log.read_bytes())] if log.is_file() else []


def saved_text(path: str | Path) -> str:
    """A file the loop wrote, or "" if it is gone."""
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def memory_files() -> dict[str, str]:
    """The agent's memory files, name -> text. Binary and hidden files are left out."""
    root = settings.memory_dir
    found: dict[str, str] = {}
    for path in sorted(root.rglob("*")) if root.is_dir() else []:
        name = path.relative_to(root)
        if path.is_file() and not any(part.startswith(".") for part in name.parts):
            try:
                found[str(name)] = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
    return found


def memory_hash(name: str) -> str | None:
    """sha256 of one memory file as the evals gate computes it, or None if there is none."""
    path = settings.memory_dir / name
    return hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest() if ".." not in Path(name).parts and path.is_file() else None


def harness_files() -> dict[str, str]:
    """The agent's source, path relative to the agent folder -> text."""
    root = settings.harness_dir
    return {str(path.relative_to(root.parent)): path.read_text(encoding="utf-8") for path in sorted(root.rglob("*.py"))}


def scenario_files(issue_id: str) -> list[Path]:
    """The scenario files the evals command line wrote for an issue: <id>.jsonl (level 1),
    <id>-L<n>.jsonl (later levels) and <id>-task.jsonl (its whole chats)."""
    folder = settings.scenarios_dir
    if not folder.is_dir():
        return []
    pattern = re.compile(rf"{re.escape(issue_id)}(-L\d+|-task)?\.jsonl")
    return sorted(p for p in folder.iterdir() if pattern.fullmatch(p.name))


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


__all__ = [
    *_config,
    "active_harness",
    "eval_traces",
    "harness_files",
    "harness_history",
    "issues_path",
    "live_trace",
    "live_traces",
    "load_issues",
    "load_reviewed",
    "memory_files",
    "memory_hash",
    "next_attempt",
    "now",
    "read_json",
    "saved_text",
    "save_change",
    "save_issue",
    "save_issues",
    "save_proposal",
    "save_report",
    "save_reviewed",
    "scenario_files",
]
