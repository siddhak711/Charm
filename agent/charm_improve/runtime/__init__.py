"""Layer 6: runtime. The loop: discover, propose, and cycle (the whole loop on the most-seen issues). Imports: service."""

from collections.abc import Callable

from ..service import *  # noqa: F403
from ..service import (
    DISCOVER_SYSTEM,
    FINDINGS_SCHEMA,
    MERGE_SCHEMA,
    MERGE_SYSTEM,
    Finding,
    ImproveError,
    Issue,
    LiveModel,
    Model,
    Trace,
    apply_groups,
    eval_traces,
    findings_from,
    live_traces,
    load_issues,
    load_reviewed,
    merge_prompt,
    now,
    ranked,
    render_trace,
    save_issues,
    save_reviewed,
    without_traces,
)
from ..service import __all__ as _service
from .cycle import cycle
from .issues import find_issue
from .propose import propose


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


__all__ = [*_service, "cycle", "discover", "find_issue", "propose", "traces"]
