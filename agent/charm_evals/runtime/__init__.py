"""Layer 6: runtime. Runs a suite live: many trials at once, timeouts, retries, resume. Imports: service."""

import asyncio
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from ..service import *  # noqa: F403
from ..service import (
    Backend,
    Case,
    EvalError,
    Manifest,
    RunOptions,
    Trial,
    Turn,
    append_trial,
    create_run,
    grade,
    load_suite,
    read_manifest,
    read_trials,
    resolve_run,
    settings,
    summarize,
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
    elif kind == "error":
        raise _AgentError(event["message"])


async def _attempt(case: Case, number: int, backend: Backend, timeout: float) -> Trial:
    turns: list[Turn] = []
    usage: dict[str, dict[str, Any]] = {}
    error: str | None = None
    thread_id = uuid.uuid4().hex  # A fresh conversation for every attempt.
    started = time.monotonic()
    try:
        # The judge runs after this block, so its tokens are not billed to the agent.
        with backend.meter() as read_usage:
            try:
                async with asyncio.timeout(timeout):
                    for message in case.turns:
                        turn: Turn = {"user": message, "steps": []}
                        turns.append(turn)
                        async for event in backend.target(thread_id, message):
                            _record(turn, event)
            finally:
                usage = read_usage()
    except TimeoutError:
        error = f"timed out after {timeout:g}s"
    except Exception as failure:  # Boundary: any failure of the agent is an unscored trial, not a crash.
        error = f"{type(failure).__name__}: {failure}"
    seconds = round(time.monotonic() - started, 3)

    checks = []
    if error is None:
        try:
            checks = await grade(case, turns, backend.judge)
        except Exception as failure:  # Boundary: a judge failure also leaves the trial unscored.
            error = f"grading failed: {type(failure).__name__}: {failure}"
    status = "error" if error else "pass" if all(c["passed"] for c in checks) else "fail"
    return {
        "case_id": case.id,
        "trial": number,
        "status": status,
        "checks": checks,
        "turns": turns,
        "error": error,
        "seconds": seconds,
        "usage": usage,
    }


def _start(options: RunOptions, backend: Backend) -> tuple[Manifest, list[Case]]:
    """Create the run folder, or reopen it. A resumed run keeps the settings it started with."""
    if options.resume:
        manifest = read_manifest(resolve_run(options.resume))
        suite = load_suite(manifest["suite"])
        if suite.sha256 != manifest["suite_sha256"]:
            raise EvalError(f'suite "{suite.name}" changed since {manifest["run_id"]} started; start a new run')
        for key in ("model", "system_prompt"):
            if backend.info.get(key) != manifest["backend"].get(key):
                raise EvalError(f'{key} differs from the one {manifest["run_id"]} started with; start a new run')
        wanted = set(manifest["case_ids"])
        return manifest, [c for c in suite.cases if c.id in wanted]

    suite = load_suite(options.suite)
    validate(suite)
    unknown = set(options.case_ids) - {c.id for c in suite.cases}
    if unknown:
        raise EvalError(f"no such case(s) in {suite.name}: {', '.join(sorted(unknown))}")
    cases = [
        c
        for c in suite.cases
        if (not options.case_ids or c.id in options.case_ids) and (not options.tags or set(options.tags) & set(c.tags))
    ]
    if not cases:
        raise EvalError("no cases match the filters")
    if options.trials < 1 or options.concurrency < 1:
        raise EvalError("trials and concurrency must be at least 1")
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    manifest: Manifest = {
        "run_id": "-".join(filter(None, [stamp, suite.name, options.label, uuid.uuid4().hex[:4]])),
        "label": options.label,
        "suite": options.suite,
        "suite_sha256": suite.sha256,
        "case_ids": [c.id for c in cases],
        "trials": options.trials,
        "concurrency": options.concurrency,
        "timeout": options.timeout,
        "retries": options.retries,
        "started_at": now.isoformat(timespec="seconds"),
        "judge_model": settings.judge_model,
        "backend": backend.info,
    }
    create_run(manifest)
    return manifest, cases


async def run_suite(options: RunOptions, backend: Backend, progress: Progress | None = None) -> str:
    """Run every pending trial, saving each as it finishes. Returns the run id."""
    manifest, cases = _start(options, backend)
    run_id = manifest["run_id"]
    scored = {(t["case_id"], t["trial"]) for t in read_trials(run_id) if t["status"] != "error"}
    pending = [(c, n) for n in range(1, manifest["trials"] + 1) for c in cases if (c.id, n) not in scored]
    gate = asyncio.Semaphore(manifest["concurrency"])
    finished = 0
    errors_in_a_row = 0
    stopped = False

    async def one(case: Case, number: int) -> None:
        nonlocal finished, errors_in_a_row, stopped
        async with gate:
            if stopped:  # Trials already waiting must not start after the run is stopped.
                return
            for _ in range(manifest["retries"] + 1):
                trial = await _attempt(case, number, backend, manifest["timeout"])
                if trial["status"] != "error":
                    break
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
            for case, number in pending:
                group.create_task(one(case, number))
    except ExceptionGroup as group:
        ours = group.subgroup(EvalError)
        raise (ours.exceptions[0] if ours else group) from None
    finally:
        write_summary(run_id, summarize(read_trials(run_id), manifest["case_ids"], manifest["trials"]))
    return run_id


__all__ = [*_service, "run_suite"]
