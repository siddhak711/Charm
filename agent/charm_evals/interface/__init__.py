"""Layer 7: interface. The command line. Imports: runtime."""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from ..runtime import (
    ArmRunner,
    Backend,
    E2ERunner,
    ExamModels,
    ExamOptions,
    Comparison,
    EvalError,
    Manifest,
    RunOptions,
    Summary,
    Tokens,
    Trial,
    active_version,
    agent_backend,
    compare,
    director_status,
    exam,
    exam_models,
    init_harness,
    is_unverified,
    learn,
    load_corpus,
    made_up_share,
    active_director,
    read_director,
    subprocess_exam_runner,
    UNVERIFIED_ABOVE,
    list_versions,
    promote,
    read_log,
    read_patch,
    read_version,
    replay,
    climb,
    rebuild,
    reproduce,
    rollback,
    subprocess_runner,
    version_info,
    list_runs,
    list_suites,
    load_suite,
    read_manifest,
    read_trials,
    resolve_run,
    run_suite,
    summarize,
    transcript,
    validate,
    validate_patch,
)


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def _range(ci: tuple[float, float] | None, signed: bool = False, note: str = "") -> str:
    if ci is None:
        return "95% interval: n/a"
    sign = "+" if signed else ""
    return f"95% interval {100 * ci[0]:{sign}.1f} to {100 * ci[1]:{sign}.1f}{note}"


def _tokens(tokens: Tokens) -> str:
    return f"{tokens['input']} in, {tokens['cache_read']} cached, {tokens['cache_write']} cache-written, {tokens['output']} out"


def _hints(manifest: Manifest, summary: Summary) -> list[str]:
    """Things a score alone hides. Each one is a reason to read transcripts before trusting it."""
    hints: list[str] = []
    regression = manifest.get("suite_kind") == "regression"
    complete = not summary["errors"] and not summary["missing"]
    broken = [c["task_id"] for c in summary["tasks"] if c["rate"] == 0 and c["failed"] >= 3]
    if broken:
        hints.append(f"0% over 3+ trials: {', '.join(broken)}. Check the task and its checks are not broken before blaming the agent.")
    slipped = [c["task_id"] for c in summary["tasks"] if c["failed"]]
    if regression and slipped:
        hints.append(f"REGRESSION: {', '.join(slipped)}. Every task in a regression suite is expected to pass every trial.")
    if not regression and complete and summary["score"] is not None and summary["score"] >= 0.95:
        hints.append("SATURATED: at 95% or above this suite no longer shows improvement. Move its tasks to a regression suite and add harder ones.")
    return hints


def _load(ref: str) -> tuple[Manifest, list[Trial], Summary]:
    manifest = read_manifest(resolve_run(ref))
    trials = read_trials(manifest["run_id"])
    return manifest, trials, summarize(trials, manifest["task_ids"], manifest["trials"])


def render_report(manifest: Manifest, trials: list[Trial], summary: Summary) -> str:
    backend = manifest["backend"]
    lines = [
        f"run     {manifest['run_id']}",
        f"suite   {manifest['suite']}  ({manifest.get('suite_kind', 'capability')}, {len(manifest['task_ids'])} tasks x {manifest['trials']} trial(s))",
        f"model   {backend.get('model')}",
        f"commit  {(backend.get('git_sha') or 'unknown')[:10]}{' + uncommitted changes' if backend.get('git_dirty') else ''}",
        "",
        f"score   {_pct(summary['score'])}  ({_range(summary['ci95'], note=' from trial counts; tasks show no spread' if summary['ci_method'] == 'trials' else '')})",
    ]
    if summary["credit"] is not None and summary["credit"] != summary["score"]:
        lines.append(f"credit  {_pct(summary['credit'])}  (partial credit: weighted share of checks passed)")
    if summary["k"] > 1:
        k = summary["k"]
        lines.append(f"pass@{k}  {_pct(summary['pass_any_k'])} of tasks pass at least once in {k} trials")
        lines.append(f"pass^{k}  {_pct(summary['pass_all_k'])} of tasks pass all {k} trials")
    lines += [
        f"trials  {summary['passed']} pass, {summary['failed']} fail, {summary['errors']} error, {summary['missing']} not run",
        f"tokens  {_tokens(summary['agent_tokens'])}",
    ]
    if any(summary["judge_tokens"].values()):
        lines.append(f"judge   {_tokens(summary['judge_tokens'])}")
    if summary["web_searches"]:
        lines.append(f"search  {summary['web_searches']} web searches")
    if summary["cost_usd"] is None:
        lines.append(f"cost    unknown: no price on file for {', '.join(summary['unpriced_models'])}")
    else:
        parts = [f"agent ${summary['agent_cost_usd']:.2f}", f"judge ${summary['judge_cost_usd']:.2f}", f"search ${summary['search_cost_usd']:.2f}"]
        lines.append(f"cost    ${summary['cost_usd']:.2f} at list prices  ({', '.join(parts)})")
    if summary["retried_attempts"]:
        lines.append(f"retries {summary['retried_attempts']} attempt(s) errored and were redone; their cost is included")
    if summary["mean_tool_calls"] is not None:
        lines.append(f"tools   {summary['mean_tool_calls']:.1f} calls mean per trial")
    if summary["mean_seconds"] is not None:
        lines.append(f"time    {summary['mean_seconds']:.1f}s mean per trial")
    if summary["errors"] or summary["missing"]:
        lines.append(f"INCOMPLETE: the score leaves out errored and unrun trials. Finish with: run --resume {manifest['run_id']}")
    shaky = [t for t in trials if is_unverified(t)]
    if shaky:
        lines.append(f"UNVERIFIED: {len(shaky)} replay trial(s) had over {100 * UNVERIFIED_ABOVE:.0f}% of tool answers made up by the stand-in, so they say little about the agent:")
        lines += [f"  {t['task_id']} #{t['trial']}: {100 * (made_up_share(t) or 0):.0f}% made up ({t.get('made_up')} of {t.get('played', 0) + t.get('made_up', 0)})" for t in shaky]
    lines += _hints(manifest, summary)
    bad = [c for c in summary["tasks"] if c["failed"] or c["errors"]]
    if bad:
        lines += ["", "tasks not fully passing:"]
    for task in bad:
        lines.append(f"  {task['task_id']}: {task['passed']} pass, {task['failed']} fail, {task['errors']} error")
        mine = [t for t in trials if t["task_id"] == task["task_id"] and t["status"] != "pass"]
        reasons = {t["error"] or "; ".join(f"{c['type']}: {c['detail']}" for c in t["checks"] if not c["passed"]) for t in mine}
        lines += [f"    - {reason[:300]}" for reason in sorted(reasons)]
    return "\n".join(lines)


def render_task(trials: list[Trial], task_id: str) -> str:
    mine = sorted((t for t in trials if t["task_id"] == task_id), key=lambda t: t["trial"])
    if not mine:
        raise EvalError(f'no trials for task "{task_id}" in this run')
    lines: list[str] = []
    for trial in mine:
        lines += [f"=== {task_id} trial {trial['trial']}: {trial['status'].upper()} ({trial['seconds']}s)"]
        if trial["error"]:
            lines.append(f"error: {trial['error']}")
        lines += [f"[{'ok' if c['passed'] else 'FAIL'}] {c['type']}: {c['detail']}" for c in trial["checks"]]
        lines += [transcript(trial["turns"], trial.get("files")), ""]
    return "\n".join(lines)


def render_comparison(a: Manifest, b: Manifest, result: Comparison) -> str:
    lines = [
        f"A  {a['run_id']}  {a['backend'].get('model')}",
        f"B  {b['run_id']}  {b['backend'].get('model')}",
        "",
        f"shared tasks  {result['shared']}",
        f"score         A {_pct(result['score_a'])}  B {_pct(result['score_b'])}",
    ]
    if result["delta"] is not None:
        lines.append(f"B minus A     {100 * result['delta']:+.1f} points  ({_range(result['ci95'], signed=True)})")
    lines.append(f"verdict       {result['verdict']}")
    if a["suite_sha256"] != b["suite_sha256"]:
        lines.append("WARNING: the two runs used different suite files. Only tasks with the same id are compared.")
    for name, ids in (("A", result["only_a"]), ("B", result["only_b"])):
        if ids:
            lines.append(f"only scored in {name}: {', '.join(ids)}")
    if result["changed"]:
        lines += ["", "tasks that moved:"]
        lines += [f"  {c['task_id']}: {_pct(c['a'])} -> {_pct(c['b'])}" for c in result["changed"]]
    return "\n".join(lines)


def _counts(rates: dict[str, int]) -> str:
    note = f", {rates['errors']} error" if rates["errors"] else ""
    return f"{rates['passed']}/{rates['scored']}{note}"


def render_gate(report: dict[str, Any]) -> str:
    lines = [
        f"replay     {report['id']}",
        f"change     {report['patch']}: {report['rationale']}" if report.get("rationale") else f"change     {report['patch']}",
        f"harness    {report['base_version']} -> {report['candidate_version']}",
        f"decision   {report['decision'].upper()}{' (promoted, now active)' if report.get('promoted') else ''}",
    ]
    lines += [f"           - {reason}" for reason in report["reasons"]]
    if report.get("ratchet_missing"):
        lines.append(f"NOT TESTED: scenarios earlier changes fixed are gone from the scenario files: {', '.join(report['ratchet_missing'])}")
    if report["scenarios"]:
        lines += ["", "scenario                              role       current   with change   verdict"]
    for s in sorted(report["scenarios"], key=lambda s: ({"origin": 0, "ratchet": 1}.get(s["role"], 2), s["task_id"])):
        mark = " (rechecked)" if s["rechecked"] else ""
        lines.append(f"{s['task_id'][:37]:37} {s['role']:10} {_counts(s['baseline']):9} {_counts(s['candidate']):13} {s['verdict']}{mark}")
    if report["decision"] == "held":
        lines += ["", f"To accept it: npm run eval -- promote --held {report['id']} --approve"]
    return "\n".join(lines)


_VERDICTS = {
    "confirmed": "CONFIRMED: it fails on the current harness",
    "flaky": "FLAKY: it fails some of the time",
    "false_alarm": "FALSE ALARM: it never fails, and the director is certified",
    "unverified": "UNVERIFIED: not enough to say",
}


def render_reproduce(report: dict[str, Any]) -> str:
    lines = [f"reproduce  {report['id']} on harness {report['version']}, director {report['director_version']} ({'certified' if report['director_certified'] else 'not certified: ' + report['director_certificate']})", ""]
    for s in report["scenarios"]:
        lines.append(f"{s['task_id']}: {_counts(s['baseline'])} pass  {_VERDICTS[s['verdict']]} ({s['reason']})")
    return "\n".join(lines)


def render_rebuild(result: dict[str, Any]) -> str:
    lines = [f"rebuild  {result['issue']}: {len(result['kept'])} kept, {len(result['skipped'])} skipped"]
    if result["file"]:
        lines.append(f"file     {result['file']}")
    lines += [f"kept     {task_id}" for task_id in result["kept"]]
    lines += [f"skipped  {s['trace_id']}: {s['reason']}" for s in result["skipped"]]
    return "\n".join(lines)


def render_climb(result: dict[str, Any]) -> str:
    said = {True: "the whole task gets done", False: "the whole task still fails", None: "cannot tell whether the whole task gets done"}
    lines = [f"next level  {result['issue']} level {result['level']}: {said[result['accomplished']]} ({result['reason']})"]
    lines += [f"chat     {t['task_id']}: {t['verdict']}" for t in result["task"]]
    lines += [f"kept     {task_id}" for task_id in result["kept"]]
    lines += [f"skipped  {s['trace_id']}: {s['reason']}" for s in result["skipped"]]
    return "\n".join(lines)


def _harness(args: argparse.Namespace) -> None:
    if args.action == "init":
        print(f"harness set up; {init_harness()} is active")
    elif args.action == "list":
        active = active_version()
        for version in list_versions():
            info = version_info(version)
            print(f"{'*' if version == active else ' '} {version}\t{info['created_at']}\t{info.get('patch') or ''}\t{info.get('rationale', '')[:80]}")
    elif args.action == "show":
        version = args.version or active_version()
        if not version:
            raise EvalError("no harness set up yet; run: harness init")
        info = version_info(version)
        print(json.dumps(info, indent=2, ensure_ascii=False))
        for path, text in read_version(version).items():
            print(f"\n--- {path}\n{text}")
    elif args.action == "log":
        for entry in read_log():
            print(json.dumps(entry, ensure_ascii=False))
    elif args.action == "rollback":
        for note in rollback(args.version):
            print(note)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="npm run eval --", description="Run and compare evals of the Charm agent.")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run a suite against the agent")
    run.add_argument("suite", nargs="?", help="suite name, or a path to a .jsonl file")
    run.add_argument("--trials", type=int, default=1, help="times to run each task (default 1)")
    run.add_argument("--concurrency", type=int, default=4, help="trials running at once (default 4)")
    run.add_argument("--timeout", type=float, default=600, help="seconds allowed per trial (default 600); a trial that runs out is a fail")
    run.add_argument("--retries", type=int, default=1, help="extra attempts for a trial that errors (default 1)")
    run.add_argument("--model", help="agent model, e.g. anthropic:claude-haiku-5-5 (default: .env.local)")
    run.add_argument("--system-prompt-file", type=Path, help="file holding the agent's system prompt")
    run.add_argument("--no-accounts", action="store_true", help="leave out mail, calendar, Drive, notes and LinkedIn (default: readable, with every send, change and delete contained)")
    run.add_argument("--label", default="", help="short name added to the run id")
    run.add_argument("--task", action="append", default=[], help="run only this task id (repeatable)")
    run.add_argument("--tag", action="append", default=[], help="run only tasks with this tag (repeatable)")
    run.add_argument("--resume", metavar="RUN", help="finish an earlier run: redo its errored and unrun trials")
    run.add_argument("--min-score", type=float, help="exit 1 if the score is below this fraction, e.g. 0.9")
    run.add_argument("--harness-version", help="run this harness version instead of the active one")
    run.add_argument("--director-version", help="replay with this director version instead of the active one")
    run.add_argument("--replay", action="store_true", help="answer every account tool from the task's recording or a stand-in model; never reach a real account")

    again = commands.add_parser("replay", help="replay an issue on the current harness: build scenarios from its chats, then run them and say which fail")
    again.add_argument("issue", nargs="?", help="issue id, read from the issues file")
    again.add_argument("--scenario", action="append", default=[], help="replay this already-built scenario instead of building from an issue (repeatable)")
    again.add_argument("--build-only", action="store_true", help="build the issue's scenarios; run nothing")
    again.add_argument("--next-level", type=int, metavar="N", help="after a fix went live: replay the issue's whole chats; if the task still fails, build level N's scenarios from where it now goes wrong")
    again.add_argument("--issues", type=Path, help="issues file (default: where discover writes it, ~/.charm/improve/issues.json)")
    again.add_argument("--issue-file", type=Path, help="one issue saved as JSON, instead of an id")
    again.add_argument("--max", type=int, help="build from at most this many evidence traces")
    again.add_argument("--model", help="agent model (default: .env.local)")
    again.add_argument("--trials", type=int, help="trials per scenario (default 5, at least 5)")
    again.add_argument("--json", action="store_true", help="print the report as JSON")

    ship = commands.add_parser("promote", help="test a proposed harness change on recorded conversations, and make it live if it passes the gate")
    ship.add_argument("patch", nargs="?", type=Path, help="the change, as a JSON patch file from propose")
    ship.add_argument("--held", metavar="REPORT", help="make live a change an earlier promote tested but held")
    ship.add_argument("--approve", action="store_true", help="with --held: accept a change the gate held for a person")
    ship.add_argument("--test-only", action="store_true", help="gate it, but do not make it live; finish later with --held")
    ship.add_argument("--model", help="agent model (default: .env.local)")
    ship.add_argument("--timeout", type=float, default=600, help="seconds allowed per trial (default 600)")
    ship.add_argument("--validate-only", action="store_true", help="check the change file without running anything: exit 0 if fit to promote, 1 if not")
    ship.add_argument("--json", action="store_true", help="print the result as JSON")

    harness = commands.add_parser("harness", help="the versioned harness: init, list, show, log, rollback")
    harness.add_argument("action", choices=["init", "list", "show", "log", "rollback"])
    harness.add_argument("version", nargs="?", help="show: which version (default active). rollback: back to which (default: undo the latest promote)")

    report = commands.add_parser("report", help="show one run's results")
    report.add_argument("run", nargs="?", default="latest")
    report.add_argument("--task", help="print every transcript of this task")
    report.add_argument("--failures", action="store_true", help="print the transcript of every trial that did not pass")

    diff = commands.add_parser("compare", help="compare two runs: B minus A")
    diff.add_argument("a")
    diff.add_argument("b")

    director = commands.add_parser("director", help="the director that plays the outside world in replays: exam, learn, status")
    director.add_argument("action", choices=["exam", "learn", "status"])
    director.add_argument("--traces", type=Path, help="folder of traces (default: the agent's trace folder)")
    director.add_argument("--labels", type=Path, help="labels file (default: evals/director/labels.jsonl)")
    director.add_argument("--limit", type=int, help="use only this many traces")
    director.add_argument("--end-to-end", action="store_true", help="exam: also replay each exam trace from its first turn (expensive)")
    director.add_argument("--trials", type=int, default=3, help="exam --end-to-end: replays per trace (default 3)")
    director.add_argument("--concurrency", type=int, default=6, help="traces graded at once (default 6)")
    director.add_argument("--version", help="exam: which director version (default: the active one)")
    director.add_argument("--dry-run", action="store_true", help="learn: show what it would change; save nothing")

    commands.add_parser("list", help="list runs, oldest first")
    check = commands.add_parser("validate", help="check suite files without running them")
    check.add_argument("suite", nargs="*", help="default: every suite")
    return parser


def _run(args: argparse.Namespace, backend: Backend | None) -> int:
    if bool(args.suite) == bool(args.resume):
        raise EvalError("give a suite, or --resume RUN, not both")
    if backend is None:
        prompt = args.system_prompt_file.read_text() if args.system_prompt_file else None
        backend = agent_backend(args.model, prompt, accounts=not args.no_accounts, harness_version=args.harness_version, replay=args.replay, director_version=args.director_version)
    if backend.max_concurrency and args.concurrency > backend.max_concurrency and not args.resume:
        print(f"note: running {backend.max_concurrency} trial(s) at a time, not {args.concurrency}: the agent has one files folder, shared by every conversation", file=sys.stderr)
    options = RunOptions(
        suite=args.suite or "",
        trials=args.trials,
        concurrency=args.concurrency,
        timeout=args.timeout,
        retries=args.retries,
        label=args.label,
        task_ids=tuple(args.task),
        tags=tuple(args.tag),
        resume=args.resume,
    )

    def progress(trial: Trial, done: int, total: int) -> None:
        note = f"  {trial['error']}" if trial["error"] else ""
        print(f"[{done}/{total}] {trial['status']:5} {trial['task_id']} #{trial['trial']} {trial['seconds']}s{note}", file=sys.stderr)

    run_id = asyncio.run(run_suite(options, backend, progress))
    manifest, trials, summary = _load(run_id)
    print(render_report(manifest, trials, summary))
    if summary["errors"] or summary["missing"]:
        return 2
    if manifest.get("suite_kind") == "regression" and summary["failed"]:
        return 1
    if args.min_score is not None and (summary["score"] is None or summary["score"] < args.min_score):
        return 1
    return 0


def _score(part: dict[str, Any] | None) -> str:
    if not part or part["score"] is None:
        return "n/a"
    ci = part.get("ci95")
    return f"{_pct(part['score'])}  ({_range(tuple(ci) if ci else None)}; {part['yes']} agree, {part['no']} differ, {part['unknown']} unknown, {part['n']} traces)"


def _cost_line(spend: dict[str, Any]) -> str:
    if spend["total_usd"] is None:
        return "cost       unknown: no price on file for " + ", ".join(spend["unpriced_models"])
    return f"cost       ${spend['total_usd']:.2f} at list prices (stand-in ${spend['stand_in_usd']:.2f}, judge ${spend['judge_usd']:.2f}, end-to-end replays ${spend['replay_usd']:.2f})"


def render_exam(report: dict[str, Any]) -> str:
    lines = [f"exam       {report['id']}", f"director   {report['director_version']}  stand-in {report['model']}  judge {report['judge_model']}", f"traces     {report['traces']} ({report['wrong_labeled_traces']} labeled wrong)"]
    lines += [f"WARNING: {w}" for w in report["warnings"] if w != "exam cannot tell directors apart"]
    for part, score in report["parts"].items():
        target = score["target"]
        lines.append(f"{part:10} {_score(score)}  target {_pct(target)}: {'met' if score['met'] else 'NOT met'}")
        control = report["controls"].get(part)
        if control:
            lines.append(f"  control  {_score(control)}  {'cleared' if report['clears_controls'].get(part) else 'NOT cleared'}")
    if report.get("end_to_end_wrong_labeled"):
        lines.append(f"  on wrong-labeled traces only: {_score(report['end_to_end_wrong_labeled'])}")
    if report.get("unverified_trials"):
        lines.append(f"  {report['unverified_trials']} replay trial(s) unverified (over {100 * UNVERIFIED_ABOVE:.0f}% of tool answers made up)")
    if "exam cannot tell directors apart" in report["warnings"]:
        lines.append(f"exam cannot tell directors apart (not cleared: {', '.join(report['cannot_tell'])})")
    lines.append(f"result     {'CERTIFIED' if report['passed'] else 'not certified'}")
    spend = report["cost"]
    lines.append(_cost_line(spend))
    for finding in report["findings"][:20]:
        lines.append(f"miss       {finding['trace_id']} {finding['part']} {finding['kind']}: {finding['lesson']}")
    if len(report["findings"]) > 20:
        lines.append(f"           ... {len(report['findings']) - 20} more in the saved exam file")
    return "\n".join(lines)


def render_learn(report: dict[str, Any]) -> str:
    lines = [f"active     {report['active']}", f"learn set  {report['learn_traces']} traces; misses {report['misses']}"]
    lines += [f"lesson     {lesson['text']}" for lesson in report["new_lessons"]]
    if report["world_changed"]:
        lines.append("world instructions rewritten")
    if report["note"]:
        lines.append(f"note       {report['note']}")
    lines += [f"gap        {g['trace_id']}: the recording lacked: {g['request']}" for g in report["gaps"]]
    lines.append(f"candidate  {report['candidate'] or 'none'}: {'KEPT, now active' if report['kept'] else 'not kept'}")
    lines += [f"           - {r}" for r in report["reasons"]]
    lines.append(_cost_line(report["cost"]))
    return "\n".join(lines)


def render_status(info: dict[str, Any]) -> str:
    cert = info["certificate"]
    lines = [
        f"active     {info['active']}  ({info['lessons']} lessons)",
        f"certificate  {'valid: ' if info['certificate_valid'] else 'not valid: '}{info['certificate_why']}" + (f"  (issued {cert['at']})" if cert else ""),
    ]
    latest = info["latest_exam"]
    if latest:
        scores = ", ".join(f"{p} {_pct(s)}" for p, s in latest["scores"].items())
        lines.append(f"last exam  {latest['id']}: {scores}; {'certified' if latest['passed'] else 'not certified'}")
    for side in ("learn", "exam"):
        c = info[side]
        lines.append(f"{side:10} {c['total']} traces ({c['right']} right, {c['wrong']} wrong)")
    if info["skipped"]:
        lines.append(f"skipped    {info['skipped']} trace(s) without a session record (version 1)")
    return "\n".join(lines)


def _director(args: argparse.Namespace, models: ExamModels | None, runner: E2ERunner | None) -> int:
    if args.action == "status":
        print(render_status(director_status(args.traces, args.labels)))
        return 0
    corpus = load_corpus(args.traces, args.labels)
    options = ExamOptions(limit=args.limit, end_to_end=args.end_to_end, trials=args.trials, concurrency=args.concurrency)
    models = models or exam_models()
    if args.action == "learn":
        print(render_learn(asyncio.run(learn(models, corpus, options, dry_run=args.dry_run, runner=runner or subprocess_exam_runner()))))
        return 0
    version = active_director()
    if args.version:
        version = read_director(args.version)
    print(f"{len(corpus.learn)} learn and {len(corpus.exam)} exam traces ({corpus.skipped} skipped: no session record)", file=sys.stderr)
    report = asyncio.run(exam(models, corpus, version, options, runner or subprocess_exam_runner(), certify=version.version == active_director().version))
    print(render_exam(report))
    return 0 if report["passed"] else 1


def _replay(args: argparse.Namespace, runner: ArmRunner | None) -> int:
    """Build an issue's scenarios from its chats, then run them on the current harness."""
    if bool(args.scenario) == bool(args.issue or args.issue_file):
        raise EvalError("give an issue (or --issue-file), or --scenario, not both")
    if args.next_level is not None:
        if args.scenario or args.build_only:
            raise EvalError("--next-level takes an issue, not --scenario or --build-only")
        result = asyncio.run(climb(args.issue, args.next_level, runner or subprocess_runner(args.model), args.issues, args.issue_file, model=args.model, trials=args.trials))
        print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else render_climb(result))
        return 0
    built: dict[str, Any] | None = None
    scenarios = args.scenario
    if not scenarios:
        result = asyncio.run(rebuild(args.issue, args.issues, args.issue_file, args.max))
        built = {k: result[k] for k in ("issue", "kept", "skipped", "cost_usd", "cost_unpriced")}
        if args.build_only or not result["kept"]:
            print(json.dumps(built, indent=2, ensure_ascii=False) if args.json else render_rebuild(result))
            return 0 if result["kept"] else 1
        if not args.json:
            print(render_rebuild(result))
        scenarios = result["kept"]
    report = asyncio.run(reproduce(scenarios, runner or subprocess_runner(args.model), model=args.model, trials=args.trials))
    if args.json:
        print(json.dumps({**report, "built": built} if built else report, indent=2, ensure_ascii=False))
    else:
        print(render_reproduce(report))
    return 0


def _promote(args: argparse.Namespace, runner: ArmRunner | None) -> int:
    """Test a change against the current harness; make it live if it passes the gate."""
    if bool(args.patch) == bool(args.held):
        raise EvalError("give a change file, or --held REPORT, not both")
    if args.held:
        print(render_gate(promote(args.held, approve=args.approve)))
        return 0
    if args.validate_only:
        errors = validate_patch(args.patch)
        if args.json:
            print(json.dumps({"ok": not errors, "errors": errors}, indent=2, ensure_ascii=False))
        else:
            print("\n".join(errors) if errors else "ok: fit to promote")
        return 1 if errors else 0
    report = asyncio.run(replay(read_patch(args.patch), runner or subprocess_runner(args.model, args.timeout), model=args.model, auto_promote=not args.test_only))
    print(json.dumps(report, indent=2, ensure_ascii=False) if args.json else render_gate(report))
    return {"promote": 0, "held": 3}.get(report["decision"], 1)


def main(argv: list[str] | None = None, backend: Backend | None = None, runner: ArmRunner | None = None, models: ExamModels | None = None, e2e: E2ERunner | None = None) -> int:
    """backend, runner, models and e2e are for tests. The command line always uses the real agent."""
    args = _parser().parse_args(argv)
    try:
        if args.command == "run":
            return _run(args, backend)
        if args.command == "replay":
            return _replay(args, runner)
        if args.command == "promote":
            return _promote(args, runner)
        if args.command == "harness":
            _harness(args)
            return 0
        if args.command == "director":
            return _director(args, models, e2e)
        if args.command == "report":
            manifest, trials, summary = _load(args.run)
            if args.task:
                print(render_task(trials, args.task))
            elif args.failures:
                failing = sorted({t["task_id"] for t in trials if t["status"] != "pass"})
                print("\n".join(render_task([t for t in trials if t["status"] != "pass"], task_id) for task_id in failing) or "every trial passed")
            else:
                print(render_report(manifest, trials, summary))
        elif args.command == "compare":
            (a, _, summary_a), (b, _, summary_b) = _load(args.a), _load(args.b)
            print(render_comparison(a, b, compare(summary_a, summary_b)))
        elif args.command == "list":
            for run_id in list_runs():
                _, _, summary = _load(run_id)
                print(f"{run_id}\t{_pct(summary['score'])}\t{summary['passed']}p {summary['failed']}f {summary['errors']}e")
        elif args.command == "validate":
            for name in args.suite or list_suites():
                suite = load_suite(name)
                validate(suite)
                proven = sum(task.reference is not None for task in suite.tasks)
                print(f"{suite.name}: {suite.kind}, {len(suite.tasks)} tasks ok, {proven} with a reference that passes its checks")
    except EvalError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


__all__ = ["main"]
