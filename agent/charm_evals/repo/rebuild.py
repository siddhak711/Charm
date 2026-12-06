"""Stored data rebuild reads and writes: live traces, the issues found in them, the director's
certificate, and the scenario files. Imports: config."""

import json
import re
from pathlib import Path
from typing import Any

from ..config import EvalError, issues_path, settings, traces_dir


def trace_file(trace_id: str) -> Path | None:
    """Where a trace id lives on disk. "live:<thread>" is a live chat; a bare name works too.
    Eval trials ("eval:...") are not live conversations and have no file."""
    name = trace_id[len("live:") :] if trace_id.startswith("live:") else trace_id
    folder = traces_dir()
    if folder is None or ":" in name or "/" in name or not name:
        return None
    path = folder / f"{name}.jsonl"
    return path if path.is_file() else None


def read_records(path: Path) -> list[dict[str, Any]]:
    """The JSON object lines of a trace. A line cut short by a crash is skipped."""
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            records.append(row)
    return records


def _issue(raw: Any, where: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not isinstance(raw.get("evidence"), list):
        raise EvalError(f'{where}: an issue needs a string "id" and a list "evidence" of {{"trace_id", "quote"}}')
    return raw


def read_issue(issue_id: str, path: Path | None = None) -> dict[str, Any]:
    """One issue from the issues file (default: where discover writes it)."""
    source = path or issues_path()
    try:
        issues = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvalError(f"cannot read issues from {source}: {error}") from None
    if not isinstance(issues, list):
        raise EvalError(f"{source}: expected a list of issues")
    for raw in issues:
        if isinstance(raw, dict) and raw.get("id") == issue_id:
            return _issue(raw, f"{source}: issue {issue_id}")
    raise EvalError(f"no issue {issue_id!r} in {source}")


def read_issue_file(path: Path) -> dict[str, Any]:
    """An issue saved on its own as JSON."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise EvalError(f"cannot read issue {path}: {error}") from None
    return _issue(raw, str(path))


def director_certified() -> bool:
    """The director has passed its exam: certificate.json in the director folder, "passed": true.
    Another part of the loop writes it. Missing or unreadable means not certified."""
    try:
        certificate = json.loads((settings.director_dir / "certificate.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return isinstance(certificate, dict) and certificate.get("passed") is True


def write_scenarios(issue_id: str, lines: list[str]) -> Path:
    """Scenario file for an issue: scenarios_dir/<issue id>.jsonl, replacing an earlier rebuild."""
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", issue_id).strip("-.") or "issue"
    path = settings.scenarios_dir / f"{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return path


__all__ = ["director_certified", "read_issue", "read_issue_file", "read_records", "trace_file", "write_scenarios"]
