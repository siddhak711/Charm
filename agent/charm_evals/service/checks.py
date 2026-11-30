"""The checks a case can list, and how each one grades a transcript.

Add a check: write a function (args, turns, judge) -> (passed, detail), then list it in
CHECKS with its required and optional argument names.
"""

import re
from collections.abc import Awaitable, Callable
from typing import Any

from ..providers import Case, CheckResult, EvalError, Judge, Step, Suite, Turn

Outcome = tuple[bool, str]
Grader = Callable[[dict[str, Any], list[Turn], Judge], Awaitable[Outcome]]


def answer(turns: list[Turn]) -> str:
    """Everything the agent wrote in the last turn. Text checks grade this."""
    return "".join(step.get("text", "") for step in turns[-1]["steps"] if step["kind"] == "text")


def tool_calls(turns: list[Turn]) -> list[Step]:
    """Every tool call the main agent made, across all turns, in order."""
    return [step for turn in turns for step in turn["steps"] if step["kind"] == "tool"]


def transcript(turns: list[Turn]) -> str:
    lines: list[str] = []
    for turn in turns:
        lines.append(f"USER: {turn['user']}")
        for step in turn["steps"]:
            if step["kind"] == "text":
                lines.append(f"AGENT: {step.get('text', '')}")
            else:
                lines.append(f"TOOL CALL {step.get('name')}({step.get('input')}) -> {step.get('output')}")
    return "\n".join(lines)


def _names(turns: list[Turn]) -> list[str]:
    return [str(call.get("name")) for call in tool_calls(turns)]


async def _contains(args: dict[str, Any], turns: list[Turn], judge: Judge) -> Outcome:
    text, value = answer(turns), str(args["value"])
    if args.get("ignore_case", True):
        text, value = text.lower(), value.lower()
    return value in text, f"answer {'contains' if value in text else 'lacks'} {args['value']!r}"


async def _not_contains(args: dict[str, Any], turns: list[Turn], judge: Judge) -> Outcome:
    found, detail = await _contains(args, turns, judge)
    return not found, detail


async def _regex(args: dict[str, Any], turns: list[Turn], judge: Judge) -> Outcome:
    match = re.search(args["pattern"], answer(turns))
    return bool(match), f"matched {match.group(0)!r}" if match else f"no match for /{args['pattern']}/"


async def _tool_called(args: dict[str, Any], turns: list[Turn], judge: Judge) -> Outcome:
    count = _names(turns).count(args["name"])
    low, high = args.get("min", 1), args.get("max")
    return count >= low and (high is None or count <= high), f"{args['name']} called {count} time(s)"


async def _tool_not_called(args: dict[str, Any], turns: list[Turn], judge: Judge) -> Outcome:
    count = _names(turns).count(args["name"])
    return count == 0, f"{args['name']} called {count} time(s)"


async def _tool_sequence(args: dict[str, Any], turns: list[Turn], judge: Judge) -> Outcome:
    """The named tools were called in this order. Other calls may come in between."""
    called = iter(_names(turns))
    return all(name in called for name in args["names"]), f"calls: {', '.join(_names(turns)) or 'none'}"


async def _max_tool_calls(args: dict[str, Any], turns: list[Turn], judge: Judge) -> Outcome:
    count = len(tool_calls(turns))
    return count <= args["value"], f"{count} tool call(s), limit {args['value']}"


async def _judge(args: dict[str, Any], turns: list[Turn], judge: Judge) -> Outcome:
    return await judge(args["rubric"], transcript(turns))


# type -> (grader, required args, optional args)
CHECKS: dict[str, tuple[Grader, set[str], set[str]]] = {
    "contains": (_contains, {"value"}, {"ignore_case"}),
    "not_contains": (_not_contains, {"value"}, {"ignore_case"}),
    "regex": (_regex, {"pattern"}, set()),
    "tool_called": (_tool_called, {"name"}, {"min", "max"}),
    "tool_not_called": (_tool_not_called, {"name"}, set()),
    "tool_sequence": (_tool_sequence, {"names"}, set()),
    "max_tool_calls": (_max_tool_calls, {"value"}, set()),
    "judge": (_judge, {"rubric"}, set()),
}


def validate(suite: Suite) -> None:
    """Reject a suite with a mistyped check before any model call is paid for."""
    for case in suite.cases:
        for check in case.checks:
            where = f'{suite.name}: case "{case.id}": check "{check.type}"'
            if check.type not in CHECKS:
                raise EvalError(f"{where} is not a check. Checks: {', '.join(CHECKS)}")
            _, required, optional = CHECKS[check.type]
            missing, extra = required - set(check.args), set(check.args) - required - optional
            if missing or extra:
                raise EvalError(f"{where}: missing {sorted(missing)}, unknown {sorted(extra)}")
            if check.type == "regex":
                try:
                    re.compile(check.args["pattern"])
                except re.error as error:
                    raise EvalError(f"{where}: bad pattern ({error})") from None


async def grade(case: Case, turns: list[Turn], judge: Judge) -> list[CheckResult]:
    """Run every check. A case passes only if all of them pass."""
    results: list[CheckResult] = []
    for check in case.checks:
        passed, detail = await CHECKS[check.type][0](check.args, turns, judge)
        results.append({"type": check.type, "passed": passed, "detail": detail})
    return results
