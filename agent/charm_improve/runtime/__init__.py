"""Layer 6: runtime. The two steps of the loop: discover and propose. Imports: service."""

from collections.abc import Callable
from pathlib import Path

from ..service import *  # noqa: F403
from ..service import (
    DISCOVER_SYSTEM,
    FINDINGS_SCHEMA,
    MERGE_SCHEMA,
    MERGE_SYSTEM,
    PROPOSE_SYSTEM,
    Finding,
    ImproveError,
    Issue,
    LiveModel,
    Model,
    Trace,
    apply_groups,
    eval_traces,
    findings_from,
    harness_files,
    harness_snapshot,
    live_traces,
    load_issues,
    load_reviewed,
    merge_prompt,
    now,
    propose_prompt,
    ranked,
    render_trace,
    save_issues,
    save_proposal,
    save_reviewed,
    without_traces,
)
from ..service import __all__ as _service


def traces(source: str = "all", reviewed: dict[str, str] | None = None) -> list[Trace]:
    """Every trace. With reviewed (trace id -> version read before), a live chat that went on
    has only its new turns marked as new."""
    found: list[Trace] = []
    if source in ("all", "live"):
        found += live_traces(reviewed)
    if source in ("all", "eval"):
        found += eval_traces()
    return found


def discover(
    model: Model | None = None,
    source: str = "all",
    reread: bool = False,
    limit: int | None = None,
    say: Callable[[str], None] = lambda line: None,
) -> tuple[int, list[Finding], list[Issue]]:
    """Read every trace not read before, and the new turns of a chat that went on (or every
    trace from its start, with reread), find problems in each, and fold them into the saved
    issues. Returns (traces read, new findings, all issues, ranked)."""
    reviewed = load_reviewed()
    todo = [t for t in traces(source, None if reread else reviewed) if reread or reviewed.get(t["id"]) != t["version"]]
    todo = [t for t in todo if any(turn["steps"] or turn["user"] for turn in t["turns"][t["new_from"] :])]
    if limit is not None:
        todo = todo[:limit]
    issues = load_issues()
    if not todo:
        return 0, [], ranked(issues)
    model = model or LiveModel()
    # A trace read again from its start replaces what was found in it before.
    again = {t["id"] for t in todo if t["new_from"] == 0 and t["id"] in reviewed}
    findings: list[Finding] = []
    for number, trace in enumerate(todo, 1):
        found = [f for part in render_trace(trace) for f in findings_from(model.json(DISCOVER_SYSTEM, part, FINDINGS_SCHEMA), trace["id"])]
        say(f"[{number}/{len(todo)}] {trace['id']}: {len(found)} finding(s)")
        findings += found
        reviewed[trace["id"]] = trace["version"]
    # Issues and the reviewed list are saved together at the end: an interrupted run saves
    # nothing, so its traces are read again next time instead of being skipped with no findings.
    if findings or again:
        issues = without_traces(issues, again)
        if findings:
            answer = model.json(MERGE_SYSTEM, merge_prompt(issues, findings), MERGE_SCHEMA)
            issues = apply_groups(issues, findings, answer, now())
        save_issues(issues)
    save_reviewed(reviewed)
    return len(todo), findings, ranked(issues)


def find_issue(issue_id: str) -> Issue:
    issues = load_issues()
    match = next((i for i in issues if i["id"].lower() == issue_id.lower()), None)
    if match is None:
        known = ", ".join(i["id"] for i in ranked(issues)) or "none yet: run discover first"
        raise ImproveError(f"no issue {issue_id!r}. Known issues: {known}")
    return match


def propose(issue_id: str, model: Model | None = None) -> Path:
    """Write a proposed harness change for one issue. Nothing is applied."""
    issue = find_issue(issue_id)
    model = model or LiveModel()
    body = model.text(PROPOSE_SYSTEM, propose_prompt(issue, harness_snapshot(harness_files(), issue)))
    evidence = "\n".join(f"- `{e['trace_id']}`: {e['quote']}" for e in issue["evidence"])
    header = (
        f"# Proposal for {issue['id']}: {issue['title']}\n\n"
        f"_Written {now()}. Not applied: read it, then make the change yourself if it holds up._\n\n"
        f"**Problem.** {issue['problem']}\n\n**Why it matters.** {issue['why_it_matters']}\n\n"
        f"**Seen in {issue['count']} trace(s).**\n{evidence}\n\n---\n\n"
    )
    return save_proposal(issue["id"], header + body.strip() + "\n")


__all__ = [*_service, "discover", "find_issue", "propose", "traces"]
