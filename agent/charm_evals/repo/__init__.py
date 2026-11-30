"""Layer 3: repo. Stored data: suite files on disk, and one folder per run. Imports: config.

A run folder holds manifest.json (what was run), trials.jsonl (one line per finished
trial, appended as they finish so a crashed run can resume), and summary.json.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

from ..config import *  # noqa: F403
from ..config import Case, Check, EvalError, Manifest, Suite, Summary, Trial, settings
from ..config import __all__ as _config


def _case(raw: Any, where: str) -> Case:
    if not isinstance(raw, dict):
        raise EvalError(f"{where}: a case must be a JSON object")
    unknown = set(raw) - {"id", "turns", "checks", "tags"}
    if unknown:
        raise EvalError(f"{where}: unknown field(s) {sorted(unknown)}")
    case_id, turns, checks, tags = raw.get("id"), raw.get("turns"), raw.get("checks"), raw.get("tags", [])
    if not isinstance(case_id, str) or not case_id:
        raise EvalError(f'{where}: "id" must be a non-empty string')
    if not isinstance(turns, list) or not turns or not all(isinstance(t, str) and t for t in turns):
        raise EvalError(f'{where}: "turns" must be a non-empty list of user messages')
    if not isinstance(checks, list) or not checks:
        raise EvalError(f'{where}: "checks" must be a non-empty list')
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise EvalError(f'{where}: "tags" must be a list of strings')
    parsed = []
    for check in checks:
        if not isinstance(check, dict) or not isinstance(check.get("type"), str):
            raise EvalError(f'{where}: every check needs a string "type"')
        parsed.append(Check(type=check["type"], args={k: v for k, v in check.items() if k != "type"}))
    return Case(id=case_id, turns=tuple(turns), checks=tuple(parsed), tags=tuple(tags))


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
    cases: list[Case] = []
    seen: set[str] = set()
    for number, line in enumerate(data.decode().splitlines(), 1):
        if not line.strip():
            continue
        where = f"{path.name}:{number}"
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as error:
            raise EvalError(f"{where}: not valid JSON ({error.msg})") from None
        case = _case(raw, where)
        if case.id in seen:
            raise EvalError(f'{where}: duplicate case id "{case.id}"')
        seen.add(case.id)
        cases.append(case)
    if not cases:
        raise EvalError(f"{path.name}: no cases")
    return Suite(name=path.stem, sha256=hashlib.sha256(data).hexdigest(), cases=tuple(cases))


def list_runs() -> list[str]:
    """Run ids, oldest first. Ids start with a UTC timestamp, so name order is time order."""
    if not settings.runs_dir.is_dir():
        return []
    return sorted(p.name for p in settings.runs_dir.iterdir() if (p / "manifest.json").is_file())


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
    with (settings.runs_dir / run_id / "trials.jsonl").open("a") as file:
        file.write(json.dumps(trial, ensure_ascii=False) + "\n")


def read_trials(run_id: str) -> list[Trial]:
    """The latest record for each (case, trial). A resumed run appends over earlier errors."""
    path = settings.runs_dir / run_id / "trials.jsonl"
    latest: dict[tuple[str, int], Trial] = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            # A run killed mid-write leaves a cut-off last line. Drop it; resume redoes that trial.
            try:
                trial: Trial = json.loads(line)
            except json.JSONDecodeError:
                continue
            latest[(trial["case_id"], trial["trial"])] = trial
    return list(latest.values())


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
    "read_trials",
    "resolve_run",
    "suite_path",
    "write_summary",
]
