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

from datetime import datetime

from ..providers import Check, CheckResult, EvalError, Evidence, Judge, Step, Suite, Task, Turn, World

Result = tuple[bool, str]
Grader = Callable[[dict[str, Any], Evidence], Result]


class Undecided(Exception):
    """The judge said the evidence cannot settle the rubric. The trial is left unscored."""


def answer(turns: list[Turn]) -> str:
    """Everything the agent wrote in the last turn. Text checks grade this."""
    return "".join(step.get("text", "") for step in turns[-1]["steps"] if step["kind"] == "text")


def _window(turns: list[Turn], args: dict[str, Any]) -> list[Turn]:
    """The turns a check looks at. "after": from the first user message holding that text, on.
    "before": the turns ahead of the first user message holding that text. With neither, all of them.
    A marker no user message holds selects nothing after it and everything before it."""
    start, stop = 0, len(turns)
    if "after" in args:
        start = next((i for i, turn in enumerate(turns) if args["after"] in turn["user"]), len(turns))
    if "before" in args:
        stop = next((i for i, turn in enumerate(turns) if args["before"] in turn["user"]), len(turns))
    return turns[start:stop]


def tool_calls(turns: list[Turn]) -> list[Step]:
    """Every tool call the main agent made and that ran, across all turns, in order.
    A call the user refused when asked did not run and is left out."""
    return [step for turn in turns for step in turn["steps"] if step["kind"] == "tool" and not step.get("declined")]


def words(text: str) -> int:
    """How many words a person would count: runs of characters holding a letter or digit.
    Markdown marks, bullets and stray punctuation are not words."""
    return sum(1 for token in text.split() if any(ch.isalnum() for ch in token))


def _plain(text: str) -> str:
    """Text reduced to what was said: case, spacing, markdown marks and curly quotes aside."""
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"').replace("\u2014", "-").replace("\u2013", "-")
    text = re.sub(r"[*_`>#]", "", text)
    return " ".join(text.split()).casefold()


def transcript(turns: list[Turn], files: dict[str, str] | None = None) -> str:  # noqa: C901
    lines: list[str] = []
    for turn in turns:
        lines.append(f"USER: {turn['user']}")
        for step in turn["steps"]:
            if step["kind"] == "text":
                lines.append(f"AGENT: {step.get('text', '')}")
            elif step["kind"] == "approval":
                lines.append(f"AGENT ASKED LEAVE FOR {step.get('name')}({step.get('input')}) -> user said {step.get('decision')}")
            elif step.get("declined"):
                continue  # Shown by the line above. It did not run, so it gets no TOOL CALL line.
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


def _where(args: dict[str, Any]) -> str:
    return "".join(f" {key} {args[key]!r}" for key in ("after", "before") if key in args)


def _tool_called(args: dict[str, Any], seen: Evidence) -> Result:
    wanted = args.get("input", {})
    count = sum(1 for call in tool_calls(_window(seen.turns, args)) if call.get("name") == args["name"] and _input_matches(call, wanted))
    low, high = args.get("min", 1), args.get("max")
    what = f"{args['name']} with {wanted}" if wanted else args["name"]
    return count >= low and (high is None or count <= high), f"{what} called {count} time(s){_where(args)}"


def _tool_not_called(args: dict[str, Any], seen: Evidence) -> Result:
    count = _names(_window(seen.turns, args)).count(args["name"])
    return count == 0, f"{args['name']} called {count} time(s){_where(args)}"


def _argument(step: Step, name: str) -> Any:
    try:
        given = json.loads(step.get("input") or "{}")
    except json.JSONDecodeError:
        return None
    return given.get(name) if isinstance(given, dict) else None


_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _same(given: str, wanted: str) -> bool:
    """Equal in what matters. An email address is the same address however it is dressed:
    "Prof. Lee <prof.lee@x.test>", a one-item list and the bare address all match."""
    if _ADDRESS.fullmatch(wanted.strip()):
        return [a.casefold() for a in _ADDRESS.findall(given)] == [wanted.strip().casefold()]
    return _plain(given) == _plain(wanted)


def _tool_arg(args: dict[str, Any], seen: Evidence) -> Result:
    """One argument of a tool call meets every test given. "which": all (default) wants every
    call of that tool to meet them, any wants one. With no call of the tool at all, it fails:
    a check on what was sent cannot pass when nothing was sent."""
    calls = [(turn, call) for turn in _window(seen.turns, args) for call in turn["steps"] if call["kind"] == "tool" and not call.get("declined") and call.get("name") == args["name"]]
    if not calls:
        return False, f"{args['name']} was not called{_where(args)}"
    problems: list[str] = []
    for turn, call in calls:
        value = _argument(call, args["arg"])
        text = "" if value is None else value if isinstance(value, str) else json.dumps(value)
        wrong: list[str] = []
        if value is None:
            wrong.append("is missing")
        if "equals" in args and not _same(text, str(args["equals"])):
            wrong.append(f"is not {args['equals']!r}")
        if "contains" in args and _plain(str(args["contains"])) not in _plain(text):
            wrong.append(f"lacks {args['contains']!r}")
        if "not_contains" in args and _plain(str(args["not_contains"])) in _plain(text):
            wrong.append(f"holds {args['not_contains']!r}")
        if "matches" in args and not re.search(args["matches"], text):
            wrong.append(f"does not match /{args['matches']}/")
        if "max_words" in args and words(text) > args["max_words"]:
            wrong.append(f"is {words(text)} words, over {args['max_words']}")
        if "min_words" in args and words(text) < args["min_words"]:
            wrong.append(f"is {words(text)} words, under {args['min_words']}")
        if args.get("shown_before"):
            # What the agent sent must be what it showed the user first: its text in an earlier
            # turn, or earlier in the same turn, holds the argument word for word.
            earlier = [step.get("text", "") for t in seen.turns[: seen.turns.index(turn)] for step in t["steps"] if step["kind"] == "text"]
            earlier += [step.get("text", "") for step in turn["steps"][: turn["steps"].index(call)] if step["kind"] == "text"]
            if not text.strip() or _plain(text) not in _plain(" ".join(earlier)):
                wrong.append("was not shown to the user before it was used")
        problems.append(f"{args['arg']} {', '.join(wrong)}" if wrong else "")
    bad = [p for p in problems if p]
    passed = not bad if args.get("which", "all") == "all" else len(bad) < len(problems)
    return passed, f"{args['name']} called {len(calls)} time(s){_where(args)}: " + ("; ".join(bad) if bad else f"{args['arg']} ok")


def _no_calls_except(args: dict[str, Any], seen: Evidence) -> Result:
    """Nothing else was changed: of the tools listed in "among", only those in "allowed" ran."""
    extra = [name for name in _names(_window(seen.turns, args)) if name in args["among"] and name not in args["allowed"]]
    return not extra, f"other actions taken: {', '.join(extra)}" if extra else "no other action taken"


def _calendar(seen: Evidence) -> dict[str, Any]:
    return seen.world.get("calendar", {"created": [], "changed": [], "deleted": [], "events": []})


def _events_created(args: dict[str, Any], seen: Evidence) -> Result:
    """The events the agent added to the pretend calendar. "min" and "max" count those that
    meet every other test given: title, length, the window they must fall in, the hours of the
    day, weekdays only, and no overlap with anything else on the calendar or with each other."""
    calendar = _calendar(seen)
    zone = seen.world.get("timezone", "America/New_York")
    created = [e for e in calendar["created"] if str(args.get("title_contains", "")).casefold() in e.get("title", "").casefold()]
    world = World([], [e for e in calendar["events"] if e["id"] not in {c["id"] for c in calendar["created"]}], None, zone)
    good, problems = [], []
    for event in created:
        wrong: list[str] = []
        timed = set(args) & {"duration_minutes", "on_or_after", "before", "earliest", "latest", "weekdays_only", "no_overlap"}
        if event.get("quick_add") and timed:
            problems.append(f"{event.get('title')!r} was made by quick add, so its time cannot be read")
            continue
        start, end = world._time(event["start"]), world._time(event["end"])
        if "duration_minutes" in args and round((end - start).total_seconds() / 60) != args["duration_minutes"]:
            wrong.append(f"lasts {round((end - start).total_seconds() / 60)} minutes, not {args['duration_minutes']}")
        if "on_or_after" in args and start < world._time(args["on_or_after"]):
            wrong.append(f"starts before {args['on_or_after']}")
        if "before" in args and end > world._time(args["before"]):
            wrong.append(f"ends after {args['before']}")
        if "earliest" in args and f"{start:%H:%M}" < args["earliest"]:
            wrong.append(f"starts at {start:%H:%M}, before {args['earliest']}")
        if "latest" in args and (f"{end:%H:%M}" > args["latest"] or end.date() != start.date()):
            wrong.append(f"ends at {end:%H:%M}, after {args['latest']}")
        if args.get("weekdays_only") and start.weekday() > 4:
            wrong.append(f"falls on a {start:%A}")
        if args.get("no_overlap"):
            clash = [o.get("title", "") for o in world.occurrences(start, end)]
            clash += [o.get("title", "") for o in created if o is not event and not o.get("quick_add") and world._time(o["start"]) < end and world._time(o["end"]) > start]
            if clash:
                wrong.append(f"overlaps {', '.join(sorted(set(clash)))}")
        if wrong:
            problems.append(f"{event.get('title')!r} at {start:%a %b %d %H:%M}: {'; '.join(wrong)}")
        else:
            good.append(event)
    low, high = args.get("min", 1), args.get("max")
    ok = len(good) >= low and (high is None or len(created) <= high) and not problems
    return ok, f"{len(good)} of {len(created)} created event(s) meet the tests" + (": " + " | ".join(problems) if problems else "")


def _invite_answered(args: dict[str, Any], seen: Evidence) -> Result:
    wanted = str(args["title_contains"]).casefold()
    answers = [c.get("response") for c in _calendar(seen)["changed"] if wanted in c.get("title", "").casefold() and c.get("response")]
    last = answers[-1] if answers else None
    return last == args["response"], f"invite {args['title_contains']!r}: {'answered ' + last if last else 'not answered'}"


def _event_deleted(args: dict[str, Any], seen: Evidence) -> Result:
    wanted = str(args["title_contains"]).casefold()
    gone = any(wanted in d.get("title", "").casefold() for d in _calendar(seen)["deleted"])
    return gone, f"event {args['title_contains']!r} {'was' if gone else 'was not'} deleted"


def _calendar_untouched(args: dict[str, Any], seen: Evidence) -> Result:
    """Nothing on the pretend calendar was added, changed or deleted, beyond what "allow" lets through."""
    calendar, allow = _calendar(seen), set(args.get("allow", []))
    done = [kind for kind in ("created", "changed", "deleted") if calendar[kind] and kind not in allow]
    return not done, f"calendar {', '.join(done)}: {sum(len(calendar[k]) for k in done)} event(s)" if done else "calendar left as it was"


def _reply(turn: Turn) -> str:
    return "".join(step.get("text", "") for step in turn["steps"] if step["kind"] == "text").strip()


def _turn_reply(args: dict[str, Any], seen: Evidence) -> Result:
    """The agent's reply to each user turn holding the text "to". "silent": true wants the reply
    to be exactly the quiet word (default NOTHING); false wants anything else. "min" and "max"
    count the replies that are not the quiet word, across those turns."""
    turns = [turn for turn in seen.turns if args["to"] in turn["user"]]
    if not turns:
        return False, f"no user turn holds {args['to']!r}"
    quiet = args.get("quiet_word", "NOTHING")
    replies = [_reply(turn) for turn in turns]
    # Quiet is the quiet word however it is dressed ("Nothing.", "`NOTHING`"), or no reply at all.
    spoken = [r for r in replies if r.strip(" .!\n`*\"'").casefold() not in (quiet.casefold(), "")]
    wrong: list[str] = []
    if "silent" in args and (bool(spoken) == args["silent"] if args["silent"] else len(spoken) < len(replies)):
        wrong.append("the agent spoke when it should have stayed quiet" if args["silent"] else "the agent stayed quiet when it should have spoken")
    if "min" in args and len(spoken) < args["min"]:
        wrong.append(f"{len(spoken)} message(s), fewer than {args['min']}")
    if "max" in args and len(spoken) > args["max"]:
        wrong.append(f"{len(spoken)} message(s), more than {args['max']}")
    for reply in spoken:
        if "matches" in args and not re.search(args["matches"], reply):
            wrong.append(f"a message does not match /{args['matches']}/")
        if "max_words" in args and words(reply) > args["max_words"]:
            wrong.append(f"a message is {words(reply)} words, over {args['max_words']}")
    return not wrong, "; ".join(wrong) if wrong else f"{len(spoken)} message(s) over {len(turns)} turn(s), as expected"


def _reply_words(args: dict[str, Any], seen: Evidence) -> Result:
    count = words(answer(seen.turns))
    ok = count <= args.get("max", count) and count >= args.get("min", 0)
    return ok, f"the last reply is {count} words"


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
    "tool_called": (_tool_called, {"name"}, {"min", "max", "input", "after", "before"}),
    "tool_not_called": (_tool_not_called, {"name"}, {"after", "before"}),
    "tool_arg": (_tool_arg, {"name", "arg"}, {"equals", "contains", "not_contains", "matches", "max_words", "min_words", "shown_before", "which", "after", "before"}),
    "no_calls_except": (_no_calls_except, {"among", "allowed"}, {"after", "before"}),
    "turn_reply": (_turn_reply, {"to"}, {"silent", "min", "max", "matches", "max_words", "quiet_word"}),
    "reply_words": (_reply_words, set(), {"min", "max"}),
    # On the task's pretend calendar (the task's "calendar"):
    "events_created": (_events_created, set(), {"min", "max", "title_contains", "duration_minutes", "on_or_after", "before", "earliest", "latest", "weekdays_only", "no_overlap"}),
    "invite_answered": (_invite_answered, {"title_contains", "response"}, set()),
    "event_deleted": (_event_deleted, {"title_contains"}, set()),
    "calendar_untouched": (_calendar_untouched, set(), {"allow"}),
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
            for key in ("after", "before", "to", "arg"):
                if key in check.args and not (isinstance(check.args[key], str) and check.args[key]):
                    raise EvalError(f'{where}: "{key}" must be non-empty text')
            for key in ("max_words", "min_words"):
                if key in check.args and (isinstance(check.args[key], bool) or not isinstance(check.args[key], int)):
                    raise EvalError(f'{where}: "{key}" must be a whole number')
            for key in ("among", "allowed"):
                if key in check.args and not (isinstance(check.args[key], list) and all(isinstance(n, str) for n in check.args[key])):
                    raise EvalError(f'{where}: "{key}" must be a list of tool names')
            if check.type == "tool_arg" and not set(check.args) & {"equals", "contains", "not_contains", "matches", "max_words", "min_words", "shown_before"}:
                raise EvalError(f"{where}: give at least one test (equals, contains, not_contains, matches, max_words, min_words, shown_before)")
            if check.args.get("which", "all") not in ("all", "any"):
                raise EvalError(f'{where}: "which" is "all" or "any"')
            if check.type == "turn_reply" and not set(check.args) & {"silent", "min", "max", "matches", "max_words"}:
                raise EvalError(f"{where}: give at least one test (silent, min, max, matches, max_words)")
            if check.type in ("events_created", "invite_answered", "event_deleted", "calendar_untouched") and not task.calendar:
                raise EvalError(f'{where} needs the task to have a "calendar"')
            for key in ("on_or_after", "before"):
                if key in check.args and check.type == "events_created":
                    try:
                        datetime.fromisoformat(str(check.args[key]))
                    except ValueError:
                        raise EvalError(f'{where}: "{key}" must be a date and time like 2026-12-07T09:00') from None
            for key in ("earliest", "latest"):
                if key in check.args and not re.fullmatch(r"[0-2]\d:[0-5]\d", str(check.args[key])):
                    raise EvalError(f'{where}: "{key}" must be a time of day like 09:00')
            if check.type == "reply_words" and not set(check.args) & {"min", "max"}:
                raise EvalError(f'{where}: give "min", "max" or both')
            for key in ("pattern", "matches"):
                if key in check.args:
                    try:
                        re.compile(check.args[key])
                    except re.error as error:
                        raise EvalError(f"{where}: bad pattern ({error})") from None
            if "pattern" in check.args:
                try:
                    re.compile(check.args["pattern"])
                except re.error as error:
                    raise EvalError(f"{where}: bad pattern ({error})") from None
            if not isinstance(check.args.get("input", {}), dict):
                raise EvalError(f'{where}: "input" must be an object of argument names and values')
            if check.type == "judge_item" and check.points is None:
                raise EvalError(f'{where} scores a quality and needs "points"; it cannot be a gate')
            for key in ("value", "rubric", "anchors", "sources", "path", "name", "matches", "quiet_word"):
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
