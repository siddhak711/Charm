"""The director's exam and its learning loop. Imports: service.

exam      grades a director version on the exam set: world fidelity, user fidelity and, if asked,
          end to end; the same grading on a blank director and an always-wrong classifier; a
          certificate when every part meets its target and clears them.
learn     runs the same two parts on the learn set, turns the misses into lessons and an
          instruction change, and keeps the new version only if the exam says it is better.
status    what is active, certified and in the corpus.
"""

import asyncio
import dataclasses
import json
import sys
import tempfile
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..service import (
    MIN_TRACES,
    MISS_KINDS,
    TARGETS,
    Corpus,
    DirectorVersion,
    EvalError,
    ExamModels,
    Finding,
    Trace,
    active_director,
    agreement_score,
    always_wrong,
    append_director_log,
    append_gaps,
    calls_of,
    cassette_text,
    certificate,
    certificate_status,
    clear_certificate,
    clears,
    cost,
    create_director,
    exam_hash,
    is_unverified,
    judge_model,
    keep,
    list_runs,
    load_corpus,
    merge_lessons,
    part_score,
    read_certificate,
    read_director,
    read_exams,
    read_manifest,
    read_trials,
    set_active_director,
    stand_in_model,
    summarize,
    transcript,
    usable,
    usage_delta,
    user_questions,
    exam_verdict,
    world_questions,
    write_certificate,
    write_exam,
)

E2ERunner = Callable[[str, str, Path, int, list[str], str, str], Awaitable[str]]
"""(harness version, model, suite file, trials, task ids, label, director version) -> run id."""

_AGENT_DIR = Path(__file__).resolve().parents[2]
_WORLD_CAP = 3000  # Characters a rewritten world instruction may have.
_BLANK_WORLD, _BLANK_USER = "no data", "ok"


@dataclasses.dataclass(frozen=True)
class ExamOptions:
    limit: int | None = None  # Only this many traces (the first by id).
    end_to_end: bool = False
    trials: int = 3
    concurrency: int = 6
    timeout: float = 600.0
    min_traces: int = MIN_TRACES  # Fewer exam traces never certify. Tests lower it.


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def blank(models: ExamModels) -> ExamModels:
    """The control: a director that knows nothing. Same judge, so the same standard."""

    async def world(*_: Any) -> str:
        return _BLANK_WORLD

    async def user(*_: Any) -> str | None:
        return _BLANK_USER

    return dataclasses.replace(models, world=world, user=user)


async def _parts(models: ExamModels, version: DirectorVersion, pool: tuple[Trace, ...], traces: list[Trace], concurrency: int, explain: bool) -> tuple[list[tuple[str, str]], list[tuple[str, str]], list[Finding]]:
    """World and user answers for every trace, judged. Misses are classified when explain is set."""
    world_rows: list[tuple[str, str]] = []
    user_rows: list[tuple[str, str]] = []
    findings: list[Finding] = []
    gate = asyncio.Semaphore(concurrency)

    async def miss(trace: Trace, part: str, context: str, real: str, got: str) -> None:
        if explain:
            kind, lesson = await models.classify(part, context, real, got)
            findings.append({"trace_id": trace.trace_id, "part": part, "kind": kind, "lesson": lesson, "real": real, "got": got})

    async def one(trace: Trace) -> None:
        async with gate:
            cassette, asked = world_questions(trace)
            given: list[tuple[str, dict[str, Any], str]] = []
            for call in asked:
                got = await models.world(version, cassette, given, call.name, call.input)
                given.append((call.name, call.input, got))  # Later answers must agree with this one, right or wrong.
                judged = await models.judge_world(cassette_text(cassette), call.name, call.input, call.output, got)
                world_rows.append((trace.trace_id, judged))
                if judged == "no":
                    await miss(trace, "world", f"{call.name}({json.dumps(call.input, ensure_ascii=False)})\nrecording so far:\n{cassette_text(cassette)}", call.output, got)
            # Never show a chat as its own example.
            others = tuple(t for t in pool if t.trace_id != trace.trace_id)
            for question in user_questions(trace):
                got = await models.user(version, others, question.earlier, question.conversation) or "(sends nothing)"
                judged = await models.judge_user(question.conversation, question.real, got)
                user_rows.append((trace.trace_id, judged))
                if judged == "no":
                    await miss(trace, "user", question.conversation[-3000:], question.real, got)

    await asyncio.gather(*(one(t) for t in traces))
    return world_rows, user_rows, findings


def _chosen(traces: tuple[Trace, ...], limit: int | None) -> list[Trace]:
    return sorted((t for t in traces if usable(t)), key=lambda t: t.trace_id)[:limit]


def _persona(trace: Trace) -> str:
    return "A real user of a personal assistant. Work out who they are and what they want from their messages, and follow what they really did."


def _suite_line(trace: Trace) -> dict[str, Any]:
    session = trace.session
    memory = session.get("memory") if isinstance(session.get("memory"), dict) else {}
    line: dict[str, Any] = {
        "id": trace.trace_id,
        "turns": [t["user"] for t in trace.turns],
        # Every replay trial must grade; the exam's judge, not these checks, says right or wrong.
        "checks": [{"type": "not_contains", "value": "\x00never"}],
        "replay": {
            "trace_id": trace.trace_id,
            "harness_version": session.get("harness_version") or "",
            "persona": _persona(trace),
            "cassette": [{"name": c.name, "input": c.input, "output": c.output} for c in calls_of(trace.turns)],
            "memory": memory,
        },
    }
    if session.get("started_local"):
        line["now"] = str(session["started_local"])[:19]
        line["timezone"] = session.get("timezone") or "America/New_York"
    return line


def subprocess_exam_runner(timeout: float = 600.0) -> E2ERunner:
    """Runs one group of replays as `python -m charm_evals run ... --replay` in a fresh process."""

    async def run(harness: str, model: str, suite: Path, trials: int, task_ids: list[str], label: str, director: str) -> str:
        command = [sys.executable, "-m", "charm_evals", "run", str(suite), "--replay", "--director-version", director]
        command += ["--trials", str(trials), "--label", label, "--timeout", str(timeout), *(f"--task={t}" for t in task_ids)]
        command += ["--harness-version", harness] if harness else []
        command += ["--model", model] if model else []
        process = await asyncio.create_subprocess_exec(*command, cwd=_AGENT_DIR, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, err = await process.communicate()
        mine = [r for r in list_runs() if read_manifest(r)["label"] == label]
        if not mine:
            raise EvalError(f"replays {label} did not start (exit {process.returncode}): {err.decode()[-2000:]}")
        return mine[-1]

    return run


async def _end_to_end(models: ExamModels, traces: list[Trace], version: DirectorVersion, options: ExamOptions, runner: E2ERunner, stamp: str) -> dict[str, Any]:
    """Replay each trace from its first turn with the director; the judge says right or wrong."""
    groups: dict[tuple[str, str], list[Trace]] = {}
    for trace in traces:
        groups.setdefault((trace.session.get("harness_version") or "", str(trace.session.get("model") or "")), []).append(trace)
    by_id = {t.trace_id: t for t in traces}
    rows: list[tuple[str, str, str]] = []
    findings: list[Finding] = []
    replays: list[dict[str, Any]] = []
    unverified = errors = 0
    gate = asyncio.Semaphore(options.concurrency)
    with tempfile.TemporaryDirectory() as folder:
        for number, ((harness, model), group) in enumerate(sorted(groups.items())):
            suite = Path(folder) / f"suite{number}.jsonl"
            suite.write_text("\n".join(json.dumps(_suite_line(t)) for t in group) + "\n")
            run_id = await runner(harness, model, suite, options.trials, [t.trace_id for t in group], f"director-exam-{stamp}-{number}", version.version)
            trials = read_trials(run_id)
            report = summarize(trials, [t.trace_id for t in group], options.trials)
            replays.append({"run_id": run_id, "cost_usd": report["cost_usd"], "unpriced_models": report["unpriced_models"]})

            async def judge(trial: Any) -> None:
                nonlocal unverified, errors
                trace = by_id[trial["task_id"]]
                if trial["status"] == "error":
                    errors += 1
                    return
                unverified += is_unverified(trial)
                async with gate:
                    text = transcript(trial["turns"])
                    said = await models.judge_replay(text, trace.note if trace.label == "wrong" else "")
                    rows.append((trace.trace_id, trace.label, said))
                    if said in ("right", "wrong") and said != trace.label:
                        kind, lesson = await models.classify("end_to_end", f"The real run went {trace.label}. {trace.note}", f"the real run went {trace.label}", f"the replay went {said}\n{text[-3000:]}")
                        findings.append({"trace_id": trace.trace_id, "part": "end_to_end", "kind": kind, "lesson": lesson, "real": trace.label, "got": said})

            await asyncio.gather(*(judge(t) for t in trials))
    return {"rows": rows, "findings": findings, "unverified": unverified, "errors": errors, "replays": replays}


def _jsonable(score: Any) -> Any:
    return {**score, "ci95": list(score["ci95"]) if score["ci95"] else None} if score else None


async def exam(
    models: ExamModels,
    corpus: Corpus,
    version: DirectorVersion,
    options: ExamOptions = ExamOptions(),
    runner: E2ERunner | None = None,
    *,
    controls: bool = True,
    certify: bool = True,
) -> dict[str, Any]:
    """Grade a director version on the exam set. Only the exam set is graded and only the learn
    set is shown to the director as examples."""
    traces = _chosen(corpus.exam, options.limit)
    if not traces:
        raise EvalError("no exam traces: the exam needs version 2 traces with at least two user turns, and labels (see agent/evals/TRACES.md)")
    stamp = _now()
    spent_before = models.spend()
    replays: list[dict[str, Any]] = []
    world_rows, user_rows, findings = await _parts(models, version, corpus.learn, traces, options.concurrency, True)
    parts = {"world": part_score(world_rows, TARGETS["world"]), "user": part_score(user_rows, TARGETS["user"])}
    reference: dict[str, Any] = {}
    if controls:
        blank_world, blank_user, _ = await _parts(blank(models), version, corpus.learn, traces, options.concurrency, False)
        reference = {"world": part_score(blank_world), "user": part_score(blank_user)}
    extra: dict[str, Any] = {}
    if options.end_to_end:
        if runner is None:
            raise EvalError("end-to-end needs a runner for the replays")
        done = await _end_to_end(models, traces, version, options, runner, stamp)
        rows = done["rows"]
        parts["end_to_end"] = agreement_score(rows, TARGETS["end_to_end"])
        extra = {"end_to_end_wrong_labeled": _jsonable(agreement_score(rows, None, only="wrong")), "unverified_trials": done["unverified"], "errored_trials": done["errors"]}
        findings += done["findings"]
        replays = done["replays"]
        if controls:
            reference["end_to_end"] = always_wrong(rows)
    result = exam_verdict(parts, reference, len(traces), options.min_traces) if controls else {"passed": False, "unmet": [p for p, s in parts.items() if not s["met"]], "cannot_tell": [], "missing": [p for p in TARGETS if p not in parts], "warnings": ["no controls were run; not certifiable"]}
    spent_after = models.spend()
    report = {
        "id": f"{stamp}-{version.version}",
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "director_version": version.version,
        "model": models.stand_in_model or stand_in_model(),
        "judge_model": models.judge_model,
        "traces": len(traces),
        "wrong_labeled_traces": sum(t.label == "wrong" for t in traces),
        "parts": {k: _jsonable(v) for k, v in parts.items()},
        "controls": {k: _jsonable(v) for k, v in reference.items()},
        "clears_controls": {k: clears(parts[k], reference[k]) for k in parts if k in reference},
        **result,
        **extra,
        "findings": findings,
        "cost": cost(usage_delta(spent_before[0], spent_after[0]), usage_delta(spent_before[1], spent_after[1]), replays),
        "replay_runs": replays,
    }
    write_exam(report["id"], report)
    if certify and options.limit is None and controls:
        write_certificate(certificate(version.version, report["model"], report["judge_model"], report["id"], len(traces), exam_hash(traces), result["passed"]))
    return report


def _cap(text: str) -> bool:
    return 0 < len(text) <= _WORLD_CAP


async def learn(models: ExamModels, corpus: Corpus, options: ExamOptions = ExamOptions(), dry_run: bool = False, runner: E2ERunner | None = None) -> dict[str, Any]:
    """Learn from the learn set; keep the new version only if the exam set says it is better."""
    active = active_director()
    spent_before = models.spend()
    exam_ids = {t.trace_id for t in corpus.exam}
    traces = _chosen(corpus.learn, options.limit)
    if not traces:
        raise EvalError("no learn traces: need version 2 traces with at least two user turns")
    if exam_ids & {t.trace_id for t in traces}:
        raise EvalError("a trace is in both sets; refusing to learn from the exam set")
    _, _, findings = await _parts(models, active, corpus.learn, traces, options.concurrency, True)
    by_kind = {k: [f for f in findings if f["kind"] == k] for k in MISS_KINDS}
    lessons = merge_lessons(active.lessons, [{"text": f["lesson"], "trace_id": f["trace_id"]} for f in by_kind["unlike_person"]])
    world = active.world
    note = ""
    if by_kind["contradicted_recording"]:
        proposed = await models.propose(active.world, by_kind["contradicted_recording"])
        if _cap(proposed):
            world = proposed
        else:
            note = f"the proposed instruction change was empty or over {_WORLD_CAP} characters, so it was dropped"
    gaps = [{"trace_id": f["trace_id"], "part": f["part"], "request": f["lesson"], "real": f["real"][:500]} for f in by_kind["missing_info"]]
    report: dict[str, Any] = {
        "active": active.version,
        "learn_traces": len(traces),
        "misses": {k: len(v) for k, v in by_kind.items()},
        "new_lessons": [dict(item) for item in lessons if item not in [dict(old) for old in active.lessons]],
        "world_changed": world != active.world,
        "gaps": gaps,
        "note": note,
        "candidate": None,
        "kept": False,
        "reasons": [],
    }
    replays: list[dict[str, Any]] = []

    def done() -> dict[str, Any]:
        """The report with what the whole learn run spent: model calls since it began, plus the exams' replays."""
        after = models.spend()
        report["cost"] = cost(usage_delta(spent_before[0], after[0]), usage_delta(spent_before[1], after[1]), replays)
        return report

    if dry_run:
        report["reasons"] = ["dry run: nothing saved"]
        return done()
    if gaps:
        append_gaps(gaps)
    if tuple(dict(x) for x in lessons) == tuple(dict(x) for x in active.lessons) and world == active.world:
        report["reasons"] = ["nothing to change"]
        return done()
    name = create_director(active.user, world, lessons, note="learn")  # type: ignore[arg-type]
    report["candidate"] = name
    candidate = read_director(name)
    try:
        before = await exam(models, corpus, active, options, runner, controls=False, certify=False)
        after = await exam(models, corpus, candidate, options, runner, controls=False, certify=False)
    except Exception as error:
        # The candidate exists on disk; leave a record of why it was never used.
        append_director_log({"event": "discarded", "version": name, "reasons": [f"the exam failed: {error}"]})
        raise
    replays += [*before["replay_runs"], *after["replay_runs"]]
    # Paired traces: reread the per-trace rates saved with each exam.
    ok, reasons = keep({k: _unjson(v) for k, v in before["parts"].items()}, {k: _unjson(v) for k, v in after["parts"].items()})
    report.update(kept=ok, reasons=reasons, exams={"active": before["id"], "candidate": after["id"]})
    if ok:
        set_active_director(name, "; ".join(reasons))
        clear_certificate()  # It was earned on the director that was just replaced.
    else:
        append_director_log({"event": "discarded", "version": name, "reasons": reasons})
    return done()


def _unjson(score: Any) -> Any:
    return {**score, "ci95": tuple(score["ci95"]) if score["ci95"] else None}


def certification(traces: Path | None = None, labels: Path | None = None, model: str | None = None, judge: str | None = None, corpus: Corpus | None = None) -> tuple[bool, str]:
    """(certified, why) for the active director, against the stand-in model, the judge model and
    the exam set as they are now."""
    exam_set = _chosen((corpus or load_corpus(traces, labels)).exam, None)
    return certificate_status(read_certificate(), active_director().version, model or stand_in_model(), judge or judge_model(), (len(exam_set), exam_hash(exam_set)), read_exams())


def director_status(traces: Path | None = None, labels: Path | None = None, model: str | None = None, judge: str | None = None) -> dict[str, Any]:
    active = active_director()
    corpus = load_corpus(traces, labels)
    valid, why = certification(model=model, judge=judge, corpus=corpus)
    latest = read_exams()[-1] if read_exams() else None
    split = lambda ts: {"total": len(ts), "right": sum(t.label == "right" for t in ts), "wrong": sum(t.label == "wrong" for t in ts)}  # noqa: E731
    return {
        "active": active.version,
        "lessons": len(active.lessons),
        "certificate": read_certificate(),
        "certificate_valid": valid,
        "certificate_why": why,
        "latest_exam": None if latest is None else {k: latest[k] for k in ("id", "director_version", "traces", "passed", "warnings") if k in latest} | {"scores": {p: s["score"] for p, s in latest["parts"].items()}},
        "learn": split(corpus.learn),
        "exam": split(corpus.exam),
        "skipped": corpus.skipped,
    }


__all__ = ["E2ERunner", "ExamOptions", "blank", "certification", "director_status", "exam", "learn", "subprocess_exam_runner"]
