"""Layer 6: runtime. Runs a suite live: many trials at once, timeouts, retries, resume. Imports: service."""

import asyncio
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from typing import Any

from ..service import *  # noqa: F403
from ..service import (
    Attempt,
    Backend,
    Task,
    EvalError,
    Evidence,
    Manifest,
    RunOptions,
    Trial,
    Turn,
    Usage,
    append_trial,
    create_run,
    grade,
    load_suite,
    read_manifest,
    read_trials,
    resolve_run,
    score,
    summarize,
    transcript,
    validate,
    write_summary,
)
from ..service import __all__ as _service

Progress = Callable[[Trial, int, int], None]


class _AgentError(Exception):
    pass


def _record(turn: Turn, event: dict[str, Any]) -> None:
    steps = turn["steps"]
    kind = event.get("type")
    if kind == "text":
        if steps and steps[-1]["kind"] == "text":
            steps[-1]["text"] = steps[-1].get("text", "") + event["text"]
        else:
            steps.append({"kind": "text", "text": event["text"]})
    elif kind == "tool":
        steps.append({"kind": "tool", "id": event["id"], "name": event["name"], "input": event["input"], "output": None})
    elif kind == "tool_result":
        for step in steps:
            if step["kind"] == "tool" and step.get("id") == event["id"]:
                step["output"] = event["output"]
    elif kind == "approval":
        steps.append({"kind": "approval", "id": event["id"], "name": event["name"], "input": event["input"]})
    elif kind == "error":
        raise _AgentError(event["message"])


def stamp(time: str, zone_name: str = "America/New_York") -> str:
    """The line put in front of a user turn on a task with a pretend clock, so the agent can
    read today's date off the message: [Mon Dec 7, 2026, 10:00 AM ET]."""
    moment = datetime.fromisoformat(time).astimezone(ZoneInfo(zone_name))
    name = {"EST": "ET", "EDT": "ET", "CST": "CT", "CDT": "CT", "MST": "MT", "MDT": "MT", "PST": "PT", "PDT": "PT"}
    zone = moment.tzname() or ""
    return f"[{moment:%a %b} {moment.day}, {moment.year}, {moment.hour % 12 or 12}:{moment:%M %p} {name.get(zone, zone)}]".replace(" ]", "]")


_MAX_PAUSES = 20  # Approval pauses allowed in one turn before the trial is called stuck.
_EXTRA_TURNS = 3  # Turns a director may add beyond the recorded ones before the trial ends.


async def _attempt(task: Task, number: int, backend: Backend, timeout: float) -> Trial:
    turns: list[Turn] = []
    files: dict[str, str] = {}
    usage: Usage = {}
    judge_usage: Usage = {}
    timed_out = False
    first_text: float | None = None
    error: str | None = None
    thread_id = uuid.uuid4().hex  # A fresh conversation for every attempt.
    started = time.monotonic()
    try:
        # The judge runs after this block, so its tokens are not billed to the agent.
        with backend.meter() as read_usage:
            try:
                async with asyncio.timeout(timeout):
                    await backend.seed(thread_id, dict(task.files))
                    if backend.stage:
                        await backend.stage(thread_id, task.replay)
                    elif task.replay:
                        raise EvalError("this task is a replay, and the backend cannot replay recordings")
                    # A director plays the user when the scenario says who that is: once the agent
                    # strays from the recording, the recorded next message may no longer fit.
                    director = backend.director if task.replay and task.replay.persona else None
                    persona = task.replay.persona if task.replay else ""
                    message: str | None = task.turns[0]
                    index = 0
                    while message is not None:
                        if task.times:
                            # The agent reads the time off the message, and its clock tool agrees.
                            # Turns the director adds happen at the time of the last recorded one.
                            at = task.times[min(index, len(task.times) - 1)]
                            message = f"{stamp(at, task.timezone)}\n{message}"
                            if backend.clock:
                                backend.clock(at)
                        turn: Turn = {"user": message, "steps": []}
                        turns.append(turn)
                        events = backend.target(thread_id, message)
                        for pause in range(_MAX_PAUSES + 1):
                            async for event in events:
                                if first_text is None and event.get("type") == "text":
                                    first_text = round(time.monotonic() - started, 3)
                                _record(turn, event)
                            # A turn that ends with unanswered requests is paused, not finished.
                            waiting = [s for s in turn["steps"] if s["kind"] == "approval" and "decision" not in s]
                            if not waiting:
                                break
                            if pause == _MAX_PAUSES:
                                raise _AgentError(f"still asking for approval after {_MAX_PAUSES} answers")
                            for step in waiting:
                                step["decision"] = await director.decide(persona, transcript(turns), step) if director else task.approvals
                            events = backend.resume(thread_id, [step["decision"] for step in waiting])
                        index += 1
                        if director:
                            more = index < len(task.turns) + (task.replay.extra_turns if task.replay else _EXTRA_TURNS)
                            message = await director.say(persona, task.turns, transcript(turns)) if more else None
                        else:
                            message = task.turns[index] if index < len(task.turns) else None
                    files = await backend.outcome(thread_id)
            finally:
                usage = read_usage()
                if task.times and backend.clock:
                    backend.clock(None)
    except TimeoutError:
        timed_out = True
    except Exception as failure:  # Boundary: any failure of the agent is an unscored trial, not a crash.
        error = f"{type(failure).__name__}: {failure}"
    seconds = round(time.monotonic() - started, 3)

    checks = []
    credit: float | None = None
    passed = False
    if timed_out:
        # Out of time is the agent's failure, not a fault of the run: it is scored as a fail
        # with no credit and is not retried. Leaving it out would flatter an agent that hangs.
        credit = 0.0
    elif error is None:
        with backend.meter() as read_judge_usage:
            try:
                checks = await grade(task, Evidence(turns=turns, files=files), backend.judge)
                credit, passed = score(task, checks)
            except Exception as failure:  # Boundary: a judge failure or "unknown" also leaves the trial unscored.
                error = f"grading failed: {type(failure).__name__}: {failure}"
            finally:
                judge_usage = read_judge_usage()
    status = "error" if error else "pass" if passed else "fail"
    answers = backend.answers() if backend.answers and task.replay else None
    return {
        "task_id": task.id,
        "trial": number,
        "status": status,
        "score": None if error else credit,
        "checks": checks,
        "turns": turns,
        "files": files,
        "error": f"timed out after {timeout:g}s" if timed_out else error,
        "seconds": seconds,
        "seconds_to_first_text": first_text,
        "usage": usage,
        "judge_usage": judge_usage,
        "web_searches": sum(s["kind"] == "tool" and s.get("name") == "web_search" for turn in turns for s in turn["steps"]),
        "earlier_attempts": [],
        **({"played": answers[0], "made_up": answers[1]} if answers else {}),
    }


def _start(options: RunOptions, backend: Backend) -> tuple[Manifest, list[Task]]:
    """Create the run folder, or reopen it. A resumed run keeps the settings it started with."""
    if options.resume:
        manifest = read_manifest(resolve_run(options.resume))
        suite = load_suite(manifest["suite"])
        if suite.sha256 != manifest["suite_sha256"]:
            raise EvalError(f'suite "{suite.name}" changed since {manifest["run_id"]} started; start a new run')
        for key in ("model", "system_prompt"):
            if backend.info.get(key) != manifest["backend"].get(key):
                raise EvalError(f'{key} differs from the one {manifest["run_id"]} started with; start a new run')
        wanted = set(manifest["task_ids"])
        return manifest, [c for c in suite.tasks if c.id in wanted]

    suite = load_suite(options.suite)
    validate(suite)
    unknown = set(options.task_ids) - {c.id for c in suite.tasks}
    if unknown:
        raise EvalError(f"no such task(s) in {suite.name}: {', '.join(sorted(unknown))}")
    tasks = [
        c
        for c in suite.tasks
        if (not options.task_ids or c.id in options.task_ids) and (not options.tags or set(options.tags) & set(c.tags))
    ]
    if not tasks:
        raise EvalError("no tasks match the filters")
    if options.trials < 1 or options.concurrency < 1:
        raise EvalError("trials and concurrency must be at least 1")
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    manifest: Manifest = {
        "run_id": "-".join(filter(None, [stamp, suite.name, options.label, uuid.uuid4().hex[:4]])),
        "label": options.label,
        "suite": options.suite,
        "suite_kind": suite.kind,
        "suite_sha256": suite.sha256,
        "task_ids": [c.id for c in tasks],
        "trials": options.trials,
        "concurrency": options.concurrency,
        "timeout": options.timeout,
        "retries": options.retries,
        "started_at": now.isoformat(timespec="microseconds"),
        "judge_model": str(backend.info.get("judge_model", "")),
        "backend": backend.info,
    }
    create_run(manifest)
    return manifest, tasks


async def run_suite(options: RunOptions, backend: Backend, progress: Progress | None = None) -> str:
    """Run every pending trial, saving each as it finishes. Returns the run id."""
    if backend.prepare:
        await backend.prepare()  # Before the manifest is written, so it records what the agent had.
    manifest, tasks = _start(options, backend)
    run_id = manifest["run_id"]
    scored = {(t["task_id"], t["trial"]) for t in read_trials(run_id) if t["status"] != "error"}
    pending = [(c, n) for n in range(1, manifest["trials"] + 1) for c in tasks if (c.id, n) not in scored]
    gate = asyncio.Semaphore(min(manifest["concurrency"], backend.max_concurrency or manifest["concurrency"]))
    finished = 0
    errors_in_a_row = 0
    stopped = False

    async def one(task: Task, number: int) -> None:
        nonlocal finished, errors_in_a_row, stopped
        async with gate:
            if stopped:  # Trials already waiting must not start after the run is stopped.
                return
            earlier: list[Attempt] = []
            for left in range(manifest["retries"], -1, -1):
                trial = await _attempt(task, number, backend, manifest["timeout"])
                if trial["status"] != "error" or not left:
                    break
                # The redone attempt was still paid for. Keep its cost with the trial.
                earlier.append({key: trial[key] for key in ("error", "seconds", "usage", "judge_usage", "web_searches")})  # type: ignore[misc]
            trial["earlier_attempts"] = earlier
            append_trial(run_id, trial)
            finished += 1
            errors_in_a_row = errors_in_a_row + 1 if trial["status"] == "error" else 0
            if progress:
                progress(trial, finished, len(pending))
            # Stop a run that is only burning money: bad key, rate limit, outage.
            if errors_in_a_row >= options.max_consecutive_errors:
                stopped = True
                raise EvalError(
                    f"{errors_in_a_row} trials in a row errored (last: {trial['error']}). "
                    f"Stopped. Fix the cause, then: run --resume {run_id}"
                )

    try:
        async with asyncio.TaskGroup() as group:
            for task, number in pending:
                group.create_task(one(task, number))
    except ExceptionGroup as group:
        ours = group.subgroup(EvalError)
        raise (ours.exceptions[0] if ours else group) from None
    finally:
        write_summary(run_id, summarize(read_trials(run_id), manifest["task_ids"], manifest["trials"]))
    return run_id


from .director import E2ERunner, ExamOptions, blank, director_status, exam, learn, subprocess_exam_runner  # noqa: E402
from .improve import ArmRunner, init_harness, promote, replay, reproduce, rollback, subprocess_runner  # noqa: E402
from .rebuild import climb, rebuild, validate_patch  # noqa: E402

__all__ = [*_service, "ArmRunner", "E2ERunner", "ExamOptions", "blank", "director_status", "exam", "learn", "subprocess_exam_runner", "init_harness", "climb", "promote", "rebuild", "replay", "reproduce", "rollback", "run_suite", "stamp", "subprocess_runner", "validate_patch"]
