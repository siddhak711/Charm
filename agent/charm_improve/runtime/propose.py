"""Propose a harness change for one issue. Imports: service."""

from pathlib import Path
from typing import Any

from ..service import (
    CHANGE_SCHEMA,
    PROPOSE_SYSTEM,
    Evals,
    ImproveError,
    Issue,
    LiveModel,
    Model,
    Proposal,
    active_harness,
    build_change,
    confirmed,
    evals_json,
    harness_files,
    harness_snapshot,
    memory_files,
    memory_hash,
    next_attempt,
    now,
    propose_prompt,
    proposal_markdown,
    read_json,
    run_evals,
    save_change,
    save_proposal,
)
from .issues import find_issue


def previous_attempts(issue: Issue, extra: list[Path] | None = None) -> list[dict[str, Any]]:
    """Earlier attempts for the prompt: each change and what the gate said about it. extra is
    gate reports saved elsewhere, whose changes are not on hand."""
    found: list[dict[str, Any]] = []
    for attempt in issue.get("attempts", []):
        change = read_json(attempt["change"]) if Path(attempt["change"]).is_file() else {}
        if attempt.get("report"):
            feedback = read_json(attempt["report"]).get("feedback", {})
        else:
            feedback = {"decision": "invalid", "reasons": attempt.get("errors", [])}
        found.append({"change": change, "feedback": feedback, "decision": attempt.get("decision", "reject")})
    for path in extra or []:
        report = read_json(path)
        found.append({"change": {"rationale": str(report.get("rationale", "")), "writes": {}}, "feedback": report.get("feedback", {}), "decision": str(report.get("decision", "reject"))})
    return found


def propose(
    issue_id: str,
    model: Model | None = None,
    evals: Evals | None = None,
    reports: list[Path] | None = None,
    origin: list[str] | None = None,
) -> Proposal:
    """Ask the model for a change to the active harness that fixes one issue, write it as a change
    file the evals command line can promote, and check it with `promote --validate-only`. A change
    that fails validation goes back to the model once with the errors. Nothing is applied."""
    issue = find_issue(issue_id)
    evals = evals or run_evals
    version, files = active_harness()
    if version is None:
        raise ImproveError("no harness is set up: run npm run eval -- harness init")
    origin = origin or confirmed(issue)
    if not origin:
        raise ImproveError(f"{issue['id']} has no confirmed scenario to fix: run improve cycle --issue {issue['id']}, or name one with --scenario")
    model = model or LiveModel()
    attempt = next_attempt(issue["id"])
    previous = previous_attempts(issue, reports)
    snapshot = harness_snapshot(harness_files(), issue)
    memory = memory_files()
    errors: list[str] = []
    for _ in range(2):
        prompt = propose_prompt(issue, snapshot, version, files, memory, origin, previous, errors)
        change = build_change(issue["id"], attempt, model.json(PROPOSE_SYSTEM, prompt, CHANGE_SCHEMA), version, origin, memory_hash)
        path = save_change(issue["id"], attempt, change)
        check = evals_json(evals, ["promote", str(path), "--validate-only"], ok=(0, 1))
        errors = [str(e) for e in check.get("errors", [])]
        if check.get("ok") and not errors:
            break
    markdown = save_proposal(issue["id"], attempt, proposal_markdown(issue, change, attempt, now(), errors))
    return {"change": path, "markdown": markdown, "attempt": attempt, "errors": errors}


__all__ = ["previous_attempts", "propose"]
