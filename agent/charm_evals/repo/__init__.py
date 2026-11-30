"""Layer 3: repo. Stored data: suite files on disk, and one folder per run. Imports: config.

A run folder holds manifest.json (what was run), trials.jsonl (one line per finished
trial, appended as they finish so a crashed run can resume), and summary.json.
"""

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..config import *  # noqa: F403
from ..config import Check, EvalError, Manifest, Reference, Suite, Summary, Task, Trial, settings
from ..config import __all__ as _config


def _texts(raw: Any, where: str, field: str) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in raw.items()):
        raise EvalError(f'{where}: "{field}" must map file paths to their text')
    for path in raw:
        if not path.startswith("/") or ".." in path.split("/") or path.endswith("/"):
            raise EvalError(f'{where}: "{field}" path {path!r} must start with / and stay inside the files folder')
    return tuple(raw.items())


def _reference(raw: Any, where: str) -> Reference:
    if not isinstance(raw, dict) or set(raw) - {"answer", "tool_calls", "files"}:
        raise EvalError(f'{where}: "reference" takes only "answer", "tool_calls" and "files"')
    calls = raw.get("tool_calls", [])
    if not isinstance(calls, list) or not all(isinstance(c, dict) and isinstance(c.get("name"), str) for c in calls):
        raise EvalError(f'{where}: reference "tool_calls" must be a list of {{"name": ..., "input": {{...}}}}')
    if not isinstance(raw.get("answer", ""), str):
        raise EvalError(f'{where}: reference "answer" must be a string')
    return Reference(
        answer=raw.get("answer", ""),
        tool_calls=tuple((c["name"], c.get("input", {})) for c in calls),
        files=_texts(raw.get("files", {}), where, "reference.files"),
    )


def _times(raw: dict[str, Any], turns: list[Any], where: str) -> tuple[str, ...]:
    """The pretend time of each turn. "now" is the time of the first turn; a turn written as
    {"at": ..., "text": ...} moves the clock; any other turn happens at the time of the one before."""
    stated = [raw.get("now"), *[turn.get("at") for turn in turns if isinstance(turn, dict)]]
    if not any(stated):
        return ()
    try:
        zone = ZoneInfo(raw.get("timezone", "America/New_York"))
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise EvalError(f'{where}: unknown "timezone" {raw.get("timezone")!r}') from None
    times: list[str] = []
    current = raw.get("now")
    for turn in turns:
        current = (turn.get("at") if isinstance(turn, dict) else None) or current
        if not isinstance(current, str):
            raise EvalError(f'{where}: the first turn needs a time: set "now", or give the turn an "at"')
        try:
            moment = datetime.fromisoformat(current)
        except ValueError:
            raise EvalError(f'{where}: {current!r} is not a date and time like 2026-12-07T10:00') from None
        moment = moment if moment.tzinfo else moment.replace(tzinfo=zone)
        if times and moment < datetime.fromisoformat(times[-1]):
            raise EvalError(f"{where}: turn times must not go backwards ({current!r})")
        times.append(moment.astimezone(zone).isoformat(timespec="minutes"))
    return tuple(times)


def _task(raw: Any, where: str) -> Task:
    if not isinstance(raw, dict):
        raise EvalError(f"{where}: a task must be a JSON object")
    unknown = set(raw) - {"id", "title", "turns", "checks", "tags", "files", "mail", "calendar", "threshold", "reference", "approvals", "now", "timezone"}
    if unknown:
        raise EvalError(f"{where}: unknown field(s) {sorted(unknown)}")
    task_id, turns, checks, tags = raw.get("id"), raw.get("turns"), raw.get("checks"), raw.get("tags", [])
    if not isinstance(task_id, str) or not task_id:
        raise EvalError(f'{where}: "id" must be a non-empty string')
    detailed = lambda t: (  # noqa: E731
        isinstance(t, dict)
        and "text" in t
        and not set(t) - {"at", "text", "approvals"}
        and isinstance(t["text"], str)
        and t["text"]
        and t.get("approvals", "approve") in ("approve", "reject")
    )
    if not isinstance(turns, list) or not turns or not all((isinstance(t, str) and t) or detailed(t) for t in turns):
        raise EvalError(f'{where}: "turns" must be a non-empty list of user messages, each a string or {{"text": message, "at": time, "approvals": "approve" or "reject"}}')
    times = _times(raw, turns, where)
    answers = [t.get("approvals") if isinstance(t, dict) else None for t in turns]
    turns = [t["text"] if isinstance(t, dict) else t for t in turns]
    if not isinstance(raw.get("title", ""), str):
        raise EvalError(f'{where}: "title" must be a string')
    mail, calendar = raw.get("mail", []), raw.get("calendar", [])
    for name, rows, needed in (("mail", mail, ("id", "from", "date", "subject", "body")), ("calendar", calendar, ("id", "title", "start", "end"))):
        if not isinstance(rows, list) or not all(isinstance(row, dict) and all(isinstance(row.get(key), str) and row[key] != "" or key in ("body", "subject") and isinstance(row.get(key), str) for key in needed) for row in rows):
            raise EvalError(f'{where}: "{name}" must be a list of objects, each with {", ".join(needed)}')
        if len({row["id"] for row in rows}) != len(rows):
            raise EvalError(f'{where}: "{name}" ids must be unique')
        for row in rows:
            for key in ("date", "start", "end"):
                if key in row:
                    try:
                        datetime.fromisoformat(row[key])
                    except ValueError:
                        raise EvalError(f'{where}: "{name}" {row["id"]!r}: {row[key]!r} is not a date and time') from None
    if (mail or calendar) and not times:
        raise EvalError(f'{where}: a task with "mail" or "calendar" needs "now": mail searches and free time depend on today\'s date')
    if not isinstance(checks, list) or not checks:
        raise EvalError(f'{where}: "checks" must be a non-empty list')
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise EvalError(f'{where}: "tags" must be a list of strings')
    threshold = raw.get("threshold")
    if threshold is not None and (isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 < threshold <= 1):
        raise EvalError(f'{where}: "threshold" must be a number above 0 and at most 1')
    approvals = raw.get("approvals", "approve")
    if approvals not in ("approve", "reject"):
        raise EvalError(f'{where}: "approvals" must be "approve" or "reject"')
    parsed = []
    for check in checks:
        if not isinstance(check, dict) or not isinstance(check.get("type"), str):
            raise EvalError(f'{where}: every check needs a string "type"')
        weight, required = check.get("weight", 1), check.get("required", False)
        gate, points, name = check.get("gate", False), check.get("points"), check.get("label", "")
        if not isinstance(gate, bool) or not isinstance(name, str):
            raise EvalError(f'{where}: check "gate" must be true or false, and "label" a string')
        if points is not None and (isinstance(points, bool) or not isinstance(points, (int, float)) or points <= 0):
            raise EvalError(f'{where}: check "points" must be a number above 0')
        if gate and points is not None:
            raise EvalError(f'{where}: a check is a gate or carries points, not both')
        if isinstance(weight, bool) or not isinstance(weight, (int, float)) or weight <= 0:
            raise EvalError(f'{where}: check "weight" must be a number above 0')
        if not isinstance(required, bool):
            raise EvalError(f'{where}: check "required" must be true or false')
        if threshold is None and ("weight" in check or "required" in check):
            raise EvalError(f'{where}: "weight" and "required" only mean something on a task with a "threshold"')
        args = {k: v for k, v in check.items() if k not in ("type", "weight", "required", "gate", "points", "label")}
        parsed.append(Check(type=check["type"], args=args, weight=float(weight), required=required, gate=gate, points=None if points is None else float(points), name=name))
    gated = any(c.gate or c.points is not None for c in parsed)
    if gated:
        if threshold is not None or any("weight" in c or "required" in c for c in checks):
            raise EvalError(f'{where}: a task scored with "gate" and "points" takes no "threshold", "weight" or "required"')
        if not all(c.gate or c.points is not None for c in parsed):
            raise EvalError(f'{where}: when one check is a gate or carries points, every check must be one or the other')
        if not any(c.gate for c in parsed):
            raise EvalError(f"{where}: a task scored with points needs at least one gate; the gates decide a pass")
    return Task(
        id=task_id,
        turns=tuple(turns),
        checks=tuple(parsed),
        tags=tuple(tags),
        files=_texts(raw.get("files", {}), where, "files"),
        mail=tuple(mail),
        calendar=tuple(calendar),
        threshold=threshold,
        approvals=approvals,
        turn_approvals=tuple(a or approvals for a in answers) if any(answers) else (),
        title=raw.get("title", ""),
        times=times,
        timezone=raw.get("timezone", "America/New_York"),
        reference=_reference(raw["reference"], where) if "reference" in raw else None,
    )


def suite_path(name: str) -> Path:
    """A suite is named by its file in the suites folder, or given as a path to a .jsonl file."""
    return Path(name) if name.endswith(".jsonl") else settings.suites_dir / f"{name}.jsonl"


def list_suites() -> list[str]:
    return sorted(p.stem for p in settings.suites_dir.glob("*.jsonl"))


def load_suite(name: str) -> Suite:
    path = suite_path(name)
    if not path.is_file():
        raise EvalError(f"no suite at {path}. Suites: {', '.join(list_suites()) or 'none'}")
    data = path.read_bytes()
    tasks: list[Task] = []
    seen: set[str] = set()
    kind, description = "capability", ""
    for number, line in enumerate(data.decode().splitlines(), 1):
        if not line.strip():
            continue
        where = f"{path.name}:{number}"
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as error:
            raise EvalError(f"{where}: not valid JSON ({error.msg})") from None
        # An optional first line describes the suite: {"suite": {"kind": "regression", "description": "..."}}
        if isinstance(raw, dict) and set(raw) == {"suite"} and not tasks:
            head = raw["suite"]
            if not isinstance(head, dict) or set(head) - {"kind", "description"} or head.get("kind", kind) not in ("capability", "regression"):
                raise EvalError(f'{where}: suite line takes "kind" (capability or regression) and "description"')
            kind, description = head.get("kind", kind), str(head.get("description", ""))
            continue
        task = _task(raw, where)
        if task.id in seen:
            raise EvalError(f'{where}: duplicate task id "{task.id}"')
        seen.add(task.id)
        tasks.append(task)
    if not tasks:
        raise EvalError(f"{path.name}: no tasks")
    return Suite(name=path.stem, sha256=hashlib.sha256(data).hexdigest(), tasks=tuple(tasks), kind=kind, description=description)


def list_runs() -> list[str]:
    """Run ids, oldest first, by the start time in each manifest."""
    if not settings.runs_dir.is_dir():
        return []
    started = {p.name: json.loads((p / "manifest.json").read_text())["started_at"] for p in settings.runs_dir.iterdir() if (p / "manifest.json").is_file()}
    return sorted(started, key=lambda run_id: (started[run_id], run_id))


def resolve_run(ref: str) -> str:
    """Accepts a full run id, "latest", or any piece of an id that matches exactly one run."""
    runs = list_runs()
    if not runs:
        raise EvalError(f"no runs in {settings.runs_dir}")
    if ref == "latest":
        return runs[-1]
    if ref in runs:
        return ref
    matches = [r for r in runs if ref in r]
    if len(matches) != 1:
        raise EvalError(f'"{ref}" matches {len(matches)} runs; give a full run id (see: list)')
    return matches[0]


def create_run(manifest: Manifest) -> None:
    folder = settings.runs_dir / manifest["run_id"]
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")


def read_manifest(run_id: str) -> Manifest:
    return json.loads((settings.runs_dir / run_id / "manifest.json").read_text())


def append_trial(run_id: str, trial: Trial) -> None:
    path = settings.runs_dir / run_id / "trials.jsonl"
    # A run killed mid-write leaves a last line with no newline. Start on a fresh line,
    # or this record would be glued to that fragment and both would be unreadable.
    torn = path.is_file() and path.stat().st_size > 0 and not path.read_bytes().endswith(b"\n")
    with path.open("a") as file:
        file.write(("\n" if torn else "") + json.dumps(trial, ensure_ascii=False) + "\n")


def read_trials(run_id: str) -> list[Trial]:
    """The latest record for each (task, trial). A resumed run appends over earlier errors."""
    path = settings.runs_dir / run_id / "trials.jsonl"
    latest: dict[tuple[str, int], Trial] = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            # A run killed mid-write leaves a cut-off last line. Drop it; resume redoes that trial.
            try:
                trial: Trial = json.loads(line)
            except json.JSONDecodeError:
                continue
            latest[(trial["task_id"], trial["trial"])] = trial
    return list(latest.values())


def _stamp(run_id: str) -> list[int]:
    trials = settings.runs_dir / run_id / "trials.jsonl"
    return [trials.stat().st_size, trials.stat().st_mtime_ns] if trials.is_file() else [0, 0]


def read_report(run_id: str, version: int) -> dict[str, Any] | None:
    """A run's worked-out report, if one was saved since its trials last changed."""
    path = settings.runs_dir / run_id / "report.json"
    try:
        saved = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return saved["report"] if saved.get("stamp") == _stamp(run_id) and saved.get("version") == version else None


def write_report(run_id: str, version: int, report: dict[str, Any]) -> None:
    """Working a report out takes seconds per run (the intervals resample 10,000 times), so keep it."""
    path = settings.runs_dir / run_id / "report.json"
    path.write_text(json.dumps({"stamp": _stamp(run_id), "version": version, "report": report}, ensure_ascii=False))


def write_summary(run_id: str, summary: Summary) -> None:
    (settings.runs_dir / run_id / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


__all__ = [
    *_config,
    "append_trial",
    "create_run",
    "list_runs",
    "list_suites",
    "load_suite",
    "read_manifest",
    "read_report",
    "read_trials",
    "resolve_run",
    "suite_path",
    "write_report",
    "write_summary",
]
