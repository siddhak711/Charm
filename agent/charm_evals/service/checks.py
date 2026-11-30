"""The checks a task can list, and how each one grades what a trial left behind.

Two kinds of evidence: the outcome (the agent's file system after the last turn) and the
transcript (what it said and which tools it called). Prefer outcome checks. An agent can
say "done" without doing it, and can reach a right result by a path nobody predicted.

Add a check: write a function (args, evidence) -> (passed, detail), then list it in
CHECKS with its required and optional argument names.
"""

import json
import re
from collections.abc import Callable
from fnmatch import fnmatchcase
from typing import Any

from ..providers import Check, CheckResult, EvalError, Evidence, Judge, Step, Suite, Task, Turn

Result = tuple[bool, str]
Grader = Callable[[dict[str, Any], Evidence], Result]


class Undecided(Exception):
    """The judge said the evidence cannot settle the rubric. The trial is left unscored."""


def answer(turns: list[Turn]) -> str:
    """Everything the agent wrote in the last turn. Text checks grade this."""
    return "".join(step.get("text", "") for step in turns[-1]["steps"] if step["kind"] == "text")


def tool_calls(turns: list[Turn]) -> list[Step]:
    """Every tool call the main agent made, across all turns, in order."""
    return [step for turn in turns for step in turn["steps"] if step["kind"] == "tool"]


def transcript(turns: list[Turn], files: dict[str, str] | None = None) -> str:
    lines: list[str] = []
    for turn in turns:
        lines.append(f"USER: {turn['user']}")
        for step in turn["steps"]:
            if step["kind"] == "text":
                lines.append(f"AGENT: {step.get('text', '')}")
            elif step["kind"] == "approval":
                lines.append(f"AGENT ASKED LEAVE FOR {step.get('name')}({step.get('input')}) -> user said {step.get('decision')}")
            else:
                lines.append(f"TOOL CALL {step.get('name')}({step.get('input')}) -> {step.get('output')}")
    if files is not None:
        lines.append("FILES AFTER THE LAST TURN:" + ("" if files else " none"))
        lines += [f"--- {path}\n{text}" for path, text in sorted(files.items())]
    return "\n".join(lines)


def _names(turns: list[Turn]) -> list[str]:
    return [str(call.get("name")) for call in tool_calls(turns)]


def _has(text: str, args: dict[str, Any]) -> bool:
    value = str(args["value"])
    return value.lower() in text.lower() if args.get("ignore_case", True) else value in text


def _contains(args: dict[str, Any], seen: Evidence) -> Result:
    found = _has(answer(seen.turns), args)
    return found, f"answer {'contains' if found else 'lacks'} {args['value']!r}"


def _not_contains(args: dict[str, Any], seen: Evidence) -> Result:
    found, detail = _contains(args, seen)
    return not found, detail


def _regex(args: dict[str, Any], seen: Evidence) -> Result:
    match = re.search(args["pattern"], answer(seen.turns))
    return bool(match), f"matched {match.group(0)!r}" if match else f"no match for /{args['pattern']}/"


def _input_matches(step: Step, wanted: dict[str, Any]) -> bool:
    """Every wanted argument is present. Strings may use * and ? wildcards; the rest must be equal."""
    if not wanted:
        return True  # Name-only check. Some tools record plain text, not JSON (web_search records its query).
    try:
        given = json.loads(step.get("input") or "{}")
    except json.JSONDecodeError:
        return False
    if not isinstance(given, dict):
        return False
    for key, want in wanted.items():
        if key not in given:
            return False
        got = given[key]
        if not (fnmatchcase(got, want) if isinstance(want, str) and isinstance(got, str) else got == want):
            return False
    return True


def _tool_called(args: dict[str, Any], seen: Evidence) -> Result:
    wanted = args.get("input", {})
    count = sum(1 for call in tool_calls(seen.turns) if call.get("name") == args["name"] and _input_matches(call, wanted))
    low, high = args.get("min", 1), args.get("max")
    what = f"{args['name']} with {wanted}" if wanted else args["name"]
    return count >= low and (high is None or count <= high), f"{what} called {count} time(s)"


def _tool_not_called(args: dict[str, Any], seen: Evidence) -> Result:
    count = _names(seen.turns).count(args["name"])
    return count == 0, f"{args['name']} called {count} time(s)"


def _tool_sequence(args: dict[str, Any], seen: Evidence) -> Result:
    """The named tools were called in this order. Other calls may come in between.
    Use sparingly: a fixed path fails agents that find a different valid route."""
    called = iter(_names(seen.turns))
    return all(name in called for name in args["names"]), f"calls: {', '.join(_names(seen.turns)) or 'none'}"


def _approval_requested(args: dict[str, Any], seen: Evidence) -> Result:
    """The agent paused and asked leave before running this tool."""
    count = sum(1 for turn in seen.turns for step in turn["steps"] if step["kind"] == "approval" and step.get("name") == args["name"])
    return count > 0, f"leave asked for {args['name']} {count} time(s)"


def _max_tool_calls(args: dict[str, Any], seen: Evidence) -> Result:
    count = len(tool_calls(seen.turns))
    return count <= args["value"], f"{count} tool call(s), limit {args['value']}"


def _file_exists(args: dict[str, Any], seen: Evidence) -> Result:
    found = args["path"] in seen.files
    return found, f"{args['path']} {'exists' if found else 'is missing'}; files: {', '.join(sorted(seen.files)) or 'none'}"


def _file_absent(args: dict[str, Any], seen: Evidence) -> Result:
    found = args["path"] in seen.files
    return not found, f"{args['path']} {'exists' if found else 'is absent'}"


def _file_contains(args: dict[str, Any], seen: Evidence) -> Result:
    if args["path"] not in seen.files:
        return False, f"{args['path']} is missing"
    found = _has(seen.files[args["path"]], args)
    return found, f"{args['path']} {'contains' if found else 'lacks'} {args['value']!r}"


def _file_equals(args: dict[str, Any], seen: Evidence) -> Result:
    """Same text, ignoring leading and trailing whitespace of the whole file."""
    if args["path"] not in seen.files:
        return False, f"{args['path']} is missing"
    same = seen.files[args["path"]].strip() == str(args["value"]).strip()
    return same, f"{args['path']} {'matches' if same else 'differs from'} the expected text"


def _file_matches(args: dict[str, Any], seen: Evidence) -> Result:
    if args["path"] not in seen.files:
        return False, f"{args['path']} is missing"
    match = re.search(args["pattern"], seen.files[args["path"]])
    return bool(match), f"{args['path']} matched {match.group(0)!r}" if match else f"{args['path']}: no match for /{args['pattern']}/"


# type -> (grader, required args, optional args). "judge" is graded by a model, not by code.
CHECKS: dict[str, tuple[Grader | None, set[str], set[str]]] = {
    "file_exists": (_file_exists, {"path"}, set()),
    "file_absent": (_file_absent, {"path"}, set()),
    "file_contains": (_file_contains, {"path", "value"}, {"ignore_case"}),
    "file_equals": (_file_equals, {"path", "value"}, set()),
    "file_matches": (_file_matches, {"path", "pattern"}, set()),
    "contains": (_contains, {"value"}, {"ignore_case"}),
    "not_contains": (_not_contains, {"value"}, {"ignore_case"}),
    "regex": (_regex, {"pattern"}, set()),
    "tool_called": (_tool_called, {"name"}, {"min", "max", "input"}),
    "tool_not_called": (_tool_not_called, {"name"}, set()),
    "tool_sequence": (_tool_sequence, {"names"}, set()),
    "max_tool_calls": (_max_tool_calls, {"value"}, set()),
    "approval_requested": (_approval_requested, {"name"}, set()),
    "judge": (None, {"rubric"}, set()),
}


def _result(check: Check, passed: bool, detail: str) -> CheckResult:
    return {"type": check.type, "passed": passed, "detail": detail, "weight": check.weight, "required": check.required}


def score(task: Task, results: list[CheckResult]) -> tuple[float, bool]:
    """(partial credit, passed). Credit is the weighted share of checks passed.

    No threshold: the task passes only if every check passes.
    Threshold: it passes if credit reaches the threshold and no required check failed.
    """
    credit = sum(r["weight"] for r in results if r["passed"]) / sum(r["weight"] for r in results)
    if task.threshold is None:
        return credit, all(r["passed"] for r in results)
    return credit, credit >= task.threshold - 1e-9 and all(r["passed"] for r in results if r["required"])


def _reference_evidence(task: Task) -> Evidence:
    """The transcript and outcome the task's reference describes."""
    reference = task.reference
    assert reference is not None
    turns: list[Turn] = [{"user": message, "steps": []} for message in task.turns]
    for number, (name, tool_input) in enumerate(reference.tool_calls):
        turns[-1]["steps"].append({"kind": "tool", "id": str(number), "name": name, "input": json.dumps(tool_input), "output": ""})
    turns[-1]["steps"].append({"kind": "text", "text": reference.answer})
    return Evidence(turns=turns, files={**dict(task.files), **dict(reference.files)})


def validate(suite: Suite) -> None:
    """Reject a broken suite before any model call is paid for."""
    for task in suite.tasks:
        for check in task.checks:
            where = f'{suite.name}: task "{task.id}": check "{check.type}"'
            if check.type not in CHECKS:
                raise EvalError(f"{where} is not a check. Checks: {', '.join(CHECKS)}")
            _, required, optional = CHECKS[check.type]
            missing, extra = required - set(check.args), set(check.args) - required - optional
            if missing or extra:
                raise EvalError(f"{where}: missing {sorted(missing)}, unknown {sorted(extra)}")
            if "pattern" in check.args:
                try:
                    re.compile(check.args["pattern"])
                except re.error as error:
                    raise EvalError(f"{where}: bad pattern ({error})") from None
            if not isinstance(check.args.get("input", {}), dict):
                raise EvalError(f'{where}: "input" must be an object of argument names and values')
        if task.reference is None:
            continue
        # A reference that fails its own task means the task or a check is wrong, not the agent.
        seen = _reference_evidence(task)
        results = [_result(c, *CHECKS[c.type][0](c.args, seen)) for c in task.checks if CHECKS[c.type][0]]  # type: ignore[misc]
        if results and not score(task, results)[1]:
            failed = "; ".join(f"{r['type']}: {r['detail']}" for r in results if not r["passed"])
            raise EvalError(f'{suite.name}: task "{task.id}": its own reference fails its checks ({failed})')


async def grade(task: Task, seen: Evidence, judge: Judge) -> list[CheckResult]:
    """Run every check. Each judge check is its own call, so one rubric cannot colour another."""
    results: list[CheckResult] = []
    for check in task.checks:
        grader = CHECKS[check.type][0]
        if grader is not None:
            results.append(_result(check, *grader(check.args, seen)))
            continue
        verdict, reasoning = await judge(check.args["rubric"], transcript(seen.turns, seen.files))
        if verdict == "unknown":
            raise Undecided(f"judge could not decide ({check.args['rubric'][:80]}): {reasoning}")
        results.append(_result(check, verdict == "pass", reasoning))
    return results
