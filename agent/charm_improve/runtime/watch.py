"""The loop as the web app's Harness tab sees it: where every issue stands, and a run narrated
stage by stage as it happens. Imports: service."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..service import (
    MEANING,
    Evals,
    ImproveError,
    Issue,
    LiveModel,
    Model,
    harness_history,
    load_issues,
    load_reviewed,
    ranked,
    read_json,
    run_evals,
    saved_text,
    status_of,
)
from .cycle import cycle
from .discover import discover

# The stages the tab shows, in order, keyed by the evals command each one runs. Replay builds the
# issue's scenarios and replays them on the current harness; promote tests a change and, if it
# passes the gate, makes it live.
STAGES = ("discover", "replay", "propose", "promote")
_STARTING = {
    ("replay", "--build-only"): "Turning the chats that show this issue into replay scenarios",
    ("replay", "--scenario"): "Replaying the scenarios on the current harness to see if the problem shows up",
    ("replay", "--next-level"): "Replaying the whole chats on the new harness to see if the task now gets done",
    ("promote", ""): "Testing the proposed change on the recorded conversations, against the current harness",
}

# One line of a run, for the stage it belongs to.
Event = dict[str, str]


def _gate(report: dict[str, Any]) -> dict[str, Any]:
    """What a gate report says, cut to what a person reads."""
    rate = lambda counts: {"passed": counts.get("passed", 0), "scored": counts.get("scored", 0)}  # noqa: E731
    return {
        "decision": report.get("decision", ""),
        "reasons": report.get("reasons", []),
        "promoted": bool(report.get("promoted")),
        "candidate_version": report.get("candidate_version"),
        "scenarios": [
            {"id": s.get("task_id", ""), "role": s.get("role", ""), "verdict": s.get("verdict", ""), "before": rate(s.get("baseline", {})), "after": rate(s.get("candidate", {}))}
            for s in report.get("scenarios", [])
        ],
    }


def _issue(issue: Issue) -> dict[str, Any]:
    attempts = []
    for number, attempt in enumerate(issue.get("attempts", []), 1):
        try:
            gate = _gate(read_json(attempt["report"])) if attempt.get("report") else None
        except ImproveError:
            gate = None
        attempts.append(
            {
                "number": number,
                "decision": attempt.get("decision", ""),
                "errors": attempt.get("errors", []),
                "proposal": saved_text(Path(attempt["change"]).with_suffix(".md")) if attempt.get("change") else "",
                "gate": gate,
            }
        )
    keep = ("id", "title", "problem", "why_it_matters", "evidence", "count", "first_seen", "last_seen", "scenarios", "cost", "note", "level", "levels")
    return {**{k: issue[k] for k in keep if k in issue}, "status": status_of(issue), "meaning": MEANING.get(status_of(issue), ""), "attempts": attempts}


def loop_state() -> dict[str, Any]:
    """Every issue, most seen first, with its scenarios, attempts and gate reports, and every
    harness version with the log of promotions."""
    versions, log = harness_history()
    return {"traces_read": len(load_reviewed()), "issues": [_issue(i) for i in ranked(load_issues())], "versions": versions, "log": log}


class _Narrated:
    """The review model, announcing the propose stage the first time it is asked for a change."""

    def __init__(self, model: Model, entering: Callable[[], None]) -> None:
        self._model, self._entering = model, entering

    @property
    def usd(self) -> float | None:
        return getattr(self._model, "usd", None)

    def json(self, system: str, user: str, schema: dict[str, Any]) -> dict[str, Any]:
        self._entering()
        return self._model.json(system, user, schema)

    def text(self, system: str, user: str) -> str:
        self._entering()
        return self._model.text(system, user)


def watched(
    kind: str,
    emit: Callable[[Event], None],
    issue_id: str | None = None,
    budget: float = 5.0,
    model: Model | None = None,
    evals: Evals | None = None,
) -> None:
    """Run discover, or the loop on one issue (the named one, else the most seen open one), and
    emit each line with the stage it belongs to. Spends money: discover and propose call the
    review model, and every evals step runs the agent."""
    stage = ["discover" if kind == "discover" else "replay"]

    def say(line: str) -> None:
        emit({"stage": stage[0], "text": line})

    def enter(name: str, line: str = "") -> None:
        if stage[0] != name:
            stage[0] = name
            if line:
                say(line)

    if kind == "discover":
        say("Reading every chat not read before, looking for where the agent fell short")
        read, findings, issues = discover(model=model, say=say)
        say(f"Read {read} chat(s), {len(findings)} new finding(s); {len(issues)} issue(s) in all" if read else "No new chats to read")
        return
    if kind != "cycle":
        raise ImproveError(f"unknown run {kind!r}: discover or cycle")
    run = evals or run_evals

    def tagged(args: list[str]) -> tuple[int, str, str]:
        if "--validate-only" in args:
            return run(args)  # Propose checking its own draft: still the propose stage.
        if args[0] in STAGES:
            stage[0] = args[0]
        starting = _STARTING.get((args[0], "--next-level" if "--next-level" in args else args[1] if args[0] == "replay" else ""))
        if starting:
            say(starting)
        code, out, err = run(args)
        if args[0] == "promote":
            try:
                answer = json.loads(out)
            except json.JSONDecodeError:
                answer = None
            decision = answer.get("decision", "") if isinstance(answer, dict) else ""
            if decision in ("promote", "held"):
                say("The change passed the gate" + ("; making it the live harness" if decision == "promote" else "; it waits for your approval"))
        return code, out, err

    narrated = _Narrated(model or LiveModel(), lambda: enter("propose", "Writing a harness change that should fix it"))
    cycle(model=narrated, evals=tagged, issue_id=issue_id, limit=1, budget=budget, say=say)


__all__ = ["STAGES", "loop_state", "watched"]
