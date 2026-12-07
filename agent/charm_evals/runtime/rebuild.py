"""Rebuild and check what the improvement loop hands in. Imports: service.

rebuild         turns an issue's evidence traces into scenarios in the scenario folder.
climb           after a fix goes live: is the whole task done now? If not, the next level's scenarios.
validate_patch  checks a proposed change without any model call or trial.
"""

import json
from pathlib import Path
from typing import Any

from ..service import (
    Ask,
    EvalError,
    Judge,
    TraceView,
    Unreplayable,
    next_level,
    read_trace,
    read_trials,
    replay_view,
    task_scenario,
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
from .improve import ArmRunner, reproduce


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


async def climb(
    issue_id: str | None,
    level: int,
    runner: ArmRunner,
    issues: Path | None = None,
    issue_file: Path | None = None,
    ask: Ask | None = None,
    judge: Judge | None = None,
    model: str | None = None,
    trials: int | None = None,
) -> dict[str, Any]:
    """After the fix for the level before went live: replay the issue's whole chats on the active
    harness and judge whether the user's task now gets done. If it reliably does not, cut the next
    level from a failed replay (the earliest point it now goes wrong) as scenarios
    <issue>-L<level>-<n>. Earlier levels' scenarios are left in place, so the gate keeps them.
    Returns {"issue", "level", "accomplished": True, False, or None when it cannot tell, "reason",
    "task": [{"task_id", "verdict", "reason"}], "kept", "skipped", "cost_usd", "cost_unpriced"}."""
    if level < 2:
        raise EvalError("--next-level must be 2 or more: level 1 is the issue's own replay")
    if bool(issue_id) == bool(issue_file):
        raise EvalError("give an issue id (with --issues PATH to read another issues file), or --issue-file PATH, not both")
    issue = read_issue_file(issue_file) if issue_file else read_issue(issue_id or "", issues)
    ask, judge = ask or ask_model, judge or model_judge
    seen: list[str] = []
    for item in issue.get("evidence", []):
        trace_id = str(item.get("trace_id", "")) if isinstance(item, dict) else ""
        if trace_id and trace_id not in seen:
            seen.append(trace_id)
    whole: dict[str, tuple[str, TraceView]] = {}  # Whole-task scenario id -> (trace id, recording).
    lines: list[str] = []
    skipped: list[dict[str, str]] = []
    kept: list[str] = []
    report: dict[str, Any] = {}
    result: dict[str, Any] = {"issue": str(issue["id"]), "level": level, "accomplished": None, "reason": "", "task": []}
    with meter() as spent:
        for trace_id in seen:
            try:
                records = _load(trace_id)
                if records is None:
                    raise Unreplayable("trace not found (only live chats can be replayed)")
                view = read_trace(records)
                lines.append(await task_scenario(issue, trace_id, len(lines) + 1, view, ask))
            except Unreplayable as error:
                skipped.append({"trace_id": trace_id, "reason": str(error)})
                continue
            whole[json.loads(lines[-1])["id"]] = (trace_id, view)
        if not whole:
            result["reason"] = "no chat could be replayed whole"
        else:
            write_scenarios(f"{issue['id']}-task", lines)
            report = await reproduce(list(whole), runner, model=model, trials=trials)
            result["task"] = [{k: s[k] for k in ("task_id", "verdict", "reason")} for s in report["scenarios"]]
            verdicts = {s["verdict"] for s in report["scenarios"]}
            failing = [s["task_id"] for s in report["scenarios"] if s["verdict"] == "confirmed"]
            if failing:
                result["accomplished"], result["reason"] = False, f"the whole task still fails on {len(failing)} of {len(whole)} chat(s)"
                done = [t for run in report.get("runs", []) for t in read_trials(run)]
                new: list[str] = []
                for task_id in failing:
                    trace_id, view = whole[task_id]
                    failed = next((t for t in done if t["task_id"] == task_id and t["status"] == "fail"), None)
                    try:
                        if failed is None:
                            raise Unreplayable("no failed replay to read")
                        line = await next_level(issue, trace_id, level, len(new) + 1, replay_view(failed["turns"], view, str(report["version"])), ask, judge)
                    except Unreplayable as error:
                        skipped.append({"trace_id": trace_id, "reason": str(error)})
                        continue
                    new.append(line)
                    kept.append(json.loads(line)["id"])
                if new:
                    write_scenarios(f"{issue['id']}-L{level}", new)
            elif verdicts == {"false_alarm"}:
                result["accomplished"], result["reason"] = True, "the whole task gets done on every replay"
            elif "flaky" in verdicts:
                result["reason"] = "the whole task gets done only sometimes"
            else:
                result["reason"] = "; ".join(sorted({str(s["reason"]) for s in report["scenarios"]}))
        usage = spent()
    cost = command_cost([usage], [])
    if report:
        unpriced = sorted({*cost["cost_unpriced"], *report.get("cost_unpriced", [])})
        both = None if unpriced or cost["cost_usd"] is None or report.get("cost_usd") is None else cost["cost_usd"] + report["cost_usd"]
        cost = {"cost_usd": both, "cost_unpriced": unpriced}
    return {**result, "kept": kept, "skipped": skipped, **cost}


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


__all__ = ["climb", "rebuild", "validate_patch"]
