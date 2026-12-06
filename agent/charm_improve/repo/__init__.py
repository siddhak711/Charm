"""Layer 3: repo. Stored data: traces on disk, and the loop's own issues and proposals. Imports: config.

Live traces are one JSONL file per conversation, one event per line, as the agent's runtime
writes them. Eval traces are the trials in each run folder's trials.jsonl.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..config import *  # noqa: F403
from ..config import ImproveError, Issue, Step, Trace, Turn, settings
from ..config import __all__ as _config


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue  # A half-written last line from a crash.
        if isinstance(row, dict):
            rows.append(row)
    return rows


def live_trace(path: Path) -> Trace:
    """Turn a live conversation's event log into turns and steps."""
    turns: list[Turn] = []
    by_id: dict[str, Step] = {}
    unanswered: list[Step] = []
    for row in _read_jsonl(path):
        kind = row.get("type")
        if kind == "user":
            turns.append({"user": str(row.get("text", "")), "steps": []})
            continue
        if not turns:
            turns.append({"user": "", "steps": []})
        steps = turns[-1]["steps"]
        if kind == "text":
            steps.append({"kind": "text", "text": str(row.get("text", ""))})
        elif kind == "tool":
            step: Step = {"kind": "tool", "id": str(row.get("id", "")), "name": str(row.get("name", "")), "input": str(row.get("input", "")), "output": None}
            by_id[step["id"]] = step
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
    stat = path.stat()
    return {"id": f"live:{path.stem}", "source": "live", "version": f"{stat.st_size}", "turns": turns, "notes": []}


def live_traces() -> list[Trace]:
    if not settings.traces_dir.is_dir():
        return []
    return [live_trace(path) for path in sorted(settings.traces_dir.glob("*.jsonl"))]


def eval_traces() -> list[Trace]:
    """Every finished trial of every eval run. Errored trials were never scored and are skipped."""
    traces: list[Trace] = []
    if not settings.eval_runs_dir.is_dir():
        return traces
    for path in sorted(settings.eval_runs_dir.glob("*/trials.jsonl")):
        run = path.parent.name
        for trial in _read_jsonl(path):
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


def load_issues() -> list[Issue]:
    return _load("issues.json", [])


def save_issues(issues: list[Issue]) -> Path:
    return _save("issues.json", issues)


def load_reviewed() -> dict[str, str]:
    """Trace id -> the version that was read."""
    return _load("reviewed.json", {})


def save_reviewed(reviewed: dict[str, str]) -> Path:
    return _save("reviewed.json", reviewed)


def save_proposal(issue_id: str, text: str) -> Path:
    path = settings.out_dir / "proposals" / f"{issue_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def harness_files() -> dict[str, str]:
    """The agent's source, path relative to the agent folder -> text."""
    root = settings.harness_dir
    return {str(path.relative_to(root.parent)): path.read_text(encoding="utf-8") for path in sorted(root.rglob("*.py"))}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


__all__ = [
    *_config,
    "eval_traces",
    "harness_files",
    "live_trace",
    "live_traces",
    "load_issues",
    "load_reviewed",
    "now",
    "save_issues",
    "save_proposal",
    "save_reviewed",
]
