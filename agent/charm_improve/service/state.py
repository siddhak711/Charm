"""Where an issue stands in the loop, what it has cost, and how to read the evals command line's answers."""

import json
from typing import Any

from ..providers import Evals, ImproveError, Issue

OPEN = ("new", "rebuilt", "confirmed", "proposing", "next_level")  # Statuses a cycle picks up on its own.
# What a person should look at first, in order, then the rest.
ORDER = ("held", "needs_you", "unverified", "flaky", "confirmed", "proposing", "next_level", "rebuilt", "new", "unreplayable", "false_alarm", "promoted")
MEANING = {
    "held": "passed the gate; needs your approval",
    "needs_you": "no accepted change after the attempts; needs you",
    "unverified": "did not fail, but the director is not certified",
    "flaky": "fails only sometimes; left alone",
    "confirmed": "fails reliably; a change is next",
    "proposing": "a change is being tried",
    "rebuilt": "replay scenarios written; not yet run",
    "new": "not looked at yet",
    "unreplayable": "cannot be replayed",
    "false_alarm": "does not fail on replay",
    "next_level": "a fix went live; next, check whether the whole task now gets done",
    "promoted": "fixed and live",
}


def status_of(issue: Issue) -> str:
    return issue.get("status", "new")


def confirmed(issue: Issue) -> list[str]:
    return [s["id"] for s in issue.get("scenarios", []) if s["verdict"] == "confirmed"]


def evals_json(evals: Evals, args: list[str], ok: tuple[int, ...] = (0,)) -> dict[str, Any]:
    """Run the evals command line with --json and read its answer. Exit codes in ok still carry an
    answer; any other exit is an error, shown as the command's own message."""
    code, out, err = evals([*args, "--json"])
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict) or (code not in ok and not out.strip().startswith("{")):
        raise ImproveError(f"eval {' '.join(args[:2])} failed (exit {code}): {(err or out).strip()[-600:] or 'no output'}")
    return data


def spent_in(answer: dict[str, Any]) -> float | None:
    """The dollars an evals answer says it spent, None when it says nothing."""
    for key in ("cost_usd", "total_usd", "usd"):
        value = answer.get(key)
        if isinstance(value, (int, float)):
            return float(value)
    cost = answer.get("cost")
    if isinstance(cost, dict):
        return spent_in(cost)
    return None


def add_cost(issue: Issue, usd: float | None) -> None:
    """Add one step's spend to the issue. A step with no price is counted apart, not as zero."""
    cost = dict(issue.get("cost") or {"usd": 0.0, "unpriced": 0})
    if usd is None:
        cost["unpriced"] = cost.get("unpriced", 0) + 1
    else:
        cost["usd"] = round(cost.get("usd", 0.0) + usd, 4)
    issue["cost"] = cost


def grouped(issues: list[Issue]) -> list[tuple[str, list[Issue]]]:
    by: dict[str, list[Issue]] = {}
    for issue in issues:
        by.setdefault(status_of(issue), []).append(issue)
    return [(s, by[s]) for s in ORDER if s in by] + [(s, v) for s, v in by.items() if s not in ORDER]
