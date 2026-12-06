"""Rebuild and check what the improvement loop hands in. Imports: service.

rebuild         turns an issue's evidence traces into scenarios in the scenario folder.
validate_patch  checks a proposed change without any model call or trial.
"""

from pathlib import Path
from typing import Any

from ..service import (
    Ask,
    EvalError,
    Judge,
    active_version,
    command_cost,
    ask_model,
    meter,
    model_judge,
    read_issue,
    read_issue_file,
    read_patch,
    read_records,
    rebuild_issue,
    scenario_lines,
    trace_file,
    unread,
    version_info,
    write_scenarios,
)


def _load(trace_id: str) -> list[dict[str, Any]] | None:
    path = trace_file(trace_id)
    return read_records(path) if path else None


async def rebuild(
    issue_id: str | None = None,
    issues: Path | None = None,
    issue_file: Path | None = None,
    limit: int | None = None,
    ask: Ask | None = None,
    judge: Judge | None = None,
) -> dict[str, Any]:
    """Scenarios for one issue, written to <scenarios>/<issue id>.jsonl. Returns
    {"issue", "kept": [scenario ids], "skipped": [{"trace_id", "reason"}], "file", "cost_usd", "cost_unpriced"}.
    Nothing is written when no scenario is kept, so an earlier rebuild's file stays."""
    if bool(issue_id) == bool(issue_file):
        raise EvalError("give an issue id (with --issues PATH to read another issues file), or --issue-file PATH, not both")
    issue = read_issue_file(issue_file) if issue_file else read_issue(issue_id or "", issues)
    with meter() as spent:  # Every model call the rebuild makes, the judge's included.
        found = await rebuild_issue(issue, _load, ask or ask_model, judge or model_judge, limit)
        usage = spent()
    path = write_scenarios(found["issue"], found["lines"]) if found["lines"] else None
    return {"issue": found["issue"], "kept": found["kept"], "skipped": found["skipped"], "file": str(path) if path else None, **command_cost([usage], [])}


def validate_patch(path: Path) -> list[str]:
    """Every reason a replay of this change file would refuse it, found without a model call.
    Empty: it is fit to replay."""
    try:
        patch = read_patch(path)
    except EvalError as error:
        return [str(error)]
    errors = []
    skipped = unread(patch)
    if skipped:
        errors.append(f"the agent does not read {', '.join(skipped)} yet, so a replay would test nothing (see AGENT_READS in charm_evals/config)")
    if not patch.base_version:
        errors.append("base_version is missing")
    else:
        try:
            version_info(patch.base_version)
        except EvalError:
            errors.append(f"base_version {patch.base_version!r} is not a harness version (active: {active_version()!r})")
    known = scenario_lines()
    unknown = [i for i in patch.origin if i not in known]
    if unknown:
        errors.append(f"no scenario(s) {', '.join(unknown)} in the scenario files")
    return errors


__all__ = ["rebuild", "validate_patch"]
