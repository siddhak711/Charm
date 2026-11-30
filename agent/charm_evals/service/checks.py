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
    # One quality, scored 2, 1 or 0 against written anchors. Carries points; never a gate.
    "judge_item": (None, {"anchors"}, {"sources"}),
}


def gated(task: Task) -> bool:
    """Scored by gates and points instead of all-must-pass or a threshold."""
    return any(check.gate or check.points is not None for check in task.checks)


def _result(check: Check, passed: bool, detail: str, status: str | None = None, share: float | None = None, evidence: list[str] | None = None) -> CheckResult:
    """share: the part of a check's points won, 1 for a pass and 0 for a fail unless given."""
    status = status or ("pass" if passed else "fail")
    earned = None
    if check.points is not None and status not in ("unknown", "skipped"):
        earned = check.points * (share if share is not None else float(passed))
    return {
        "type": check.type,
        "passed": passed,
        "detail": detail,
        "weight": check.weight,
        "required": check.required,
        "name": check.name or check.type,
        "gate": check.gate,
        "points": check.points,
        "earned": earned,
        "status": status,  # type: ignore[typeddict-item]
        "evidence": evidence or [],
    }


def score(task: Task, results: list[CheckResult]) -> tuple[float, bool]:
    """(partial credit, passed). Credit is the weighted share of checks passed.

    No threshold: the task passes only if every check passes.
    Threshold: it passes if credit reaches the threshold and no required check failed.
    Gates and points: it passes if every gate passes. Credit is the share of points won, and
    is 0 when a gate fails: a miss on a gate is a miss on the task, whatever else went well.
    Points the judge could not decide are left out of both sides of the share.
    """
    if gated(task):
        passed = all(r["passed"] for r in results if r.get("gate"))
        if not passed:
            return 0.0, False
        counted = [r for r in results if r.get("points") is not None and r.get("earned") is not None]
        total = sum(r["points"] for r in counted)  # type: ignore[misc]
        return (sum(r["earned"] for r in counted) / total if total else 1.0), True  # type: ignore[misc]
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
            if check.type == "judge_item" and check.points is None:
                raise EvalError(f'{where} scores a quality and needs "points"; it cannot be a gate')
            for key in ("value", "rubric", "anchors", "sources", "path", "name"):
                if key in check.args and key != "value" and not isinstance(check.args[key], str):
                    raise EvalError(f'{where}: "{key}" must be text')
            if check.type in ("contains", "not_contains", "file_contains") and not str(check.args["value"]):
                raise EvalError(f'{where}: "value" is empty, which every text contains')
            for key in ("min", "max"):
                if key in check.args and (isinstance(check.args[key], bool) or not isinstance(check.args[key], int)):
                    raise EvalError(f'{where}: "{key}" must be a whole number')
            if check.type == "max_tool_calls" and (isinstance(check.args["value"], bool) or not isinstance(check.args["value"], int)):
                raise EvalError(f'{where}: "value" must be a whole number')
            if check.type == "tool_sequence" and not (isinstance(check.args["names"], list) and all(isinstance(n, str) for n in check.args["names"])):
                raise EvalError(f'{where}: "names" must be a list of tool names')
        if task.reference is None:
            continue
        # A reference that fails its own task means the task or a check is wrong, not the agent.
        seen = _reference_evidence(task)
        results = [_result(c, *CHECKS[c.type][0](c.args, seen)) for c in task.checks if CHECKS[c.type][0]]  # type: ignore[misc]
        if results and not score(task, results)[1]:
            failed = "; ".join(f"{r['type']}: {r['detail']}" for r in results if not r["passed"])
            raise EvalError(f'{suite.name}: task "{task.id}": its own reference fails its checks ({failed})')


def _item_rubric(check: Check) -> str:
    sources = f"\n\nSOURCES (the only outside facts you may use):\n{check.args['sources']}" if check.args.get("sources") else ""
    return (
        f"ITEM: {check.name or 'quality'}\n"
        "Score this one item against the anchors. Answer pass if the 2 anchor is met, partial if the "
        "1 anchor is met, fail if the 0 anchor is met. A longer answer earns nothing extra unless an "
        "anchor asks for it. Answer unknown only if the text fits two anchors, no anchor covers it, or "
        "a source you need is missing.\n"
        f"ANCHORS:\n{check.args['anchors']}{sources}"
    )


def _squash(text: str) -> str:
    return " ".join(text.split())


async def _ask(check: Check, shown: str, judge: Judge) -> CheckResult:
    """One judge call for one check. A verdict that rests on words the transcript does not hold
    is not trusted: it becomes unknown, the same as a judge that could not decide."""
    item = check.type == "judge_item"
    verdict, reasoning, *rest = await judge(_item_rubric(check) if item else check.args["rubric"], shown)
    quotes = [str(q) for q in (rest[0] if rest else []) if str(q).strip()]
    made_up = [q for q in quotes if _squash(q) not in _squash(shown)]
    if made_up and verdict in ("pass", "partial"):
        verdict, reasoning = "unknown", f"the judge quoted text that is not in the transcript ({made_up[0][:80]!r}); its reasoning was: {reasoning}"
    if verdict == "partial" and not item:
        verdict = "fail"  # A plain rubric is met or it is not.
    share = {"pass": 1.0, "partial": 0.5}.get(verdict, 0.0)
    return _result(check, verdict == "pass", reasoning, status=verdict, share=share, evidence=quotes)


async def grade(task: Task, seen: Evidence, judge: Judge) -> list[CheckResult]:
    """Run every check. Each judge check is its own call, so one rubric cannot colour another.

    On a task scored by gates, code checks run first because they are free. Once any gate has
    failed the trial has failed, so the judge calls still to come are skipped, not paid for.
    """
    if not gated(task):
        results: list[CheckResult] = []
        for check in task.checks:
            grader = CHECKS[check.type][0]
            if grader is not None:
                results.append(_result(check, *grader(check.args, seen)))
                continue
            result = await _ask(check, transcript(seen.turns, seen.files), judge)
            if result["status"] == "unknown":
                raise Undecided(f"judge could not decide ({check.args['rubric'][:80]}): {result['detail']}")
            results.append(result)
        return results

    done: dict[int, CheckResult] = {}
    for index, check in enumerate(task.checks):
        grader = CHECKS[check.type][0]
        if grader is not None:
            done[index] = _result(check, *grader(check.args, seen))
    failed = any(not r["passed"] for r in done.values() if r.get("gate"))
    shown = transcript(seen.turns, seen.files)
    judged = [i for i, c in enumerate(task.checks) if CHECKS[c.type][0] is None]
    for index in sorted(judged, key=lambda i: not task.checks[i].gate):  # Gates before points.
        check = task.checks[index]
        if failed:
            done[index] = _result(check, False, "not graded: a gate had already failed", status="skipped")
            continue
        result = await _ask(check, shown, judge)
        if check.gate and result["status"] == "unknown":
            raise Undecided(f"judge could not decide gate {check.name or check.type}: {result['detail']}")
        done[index] = result
        failed = failed or (check.gate and not result["passed"])
    return [done[i] for i in range(len(task.checks))]
