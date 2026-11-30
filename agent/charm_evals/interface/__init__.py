"""Layer 7: interface. The command line. Imports: runtime."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from ..runtime import (
    Backend,
    Comparison,
    EvalError,
    Manifest,
    RunOptions,
    Summary,
    Tokens,
    Trial,
    agent_backend,
    compare,
    read_report,
    run_data,
    settings,
    write_report,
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


_REPORT_VERSION = 1  # Raise when run_data changes shape, so saved reports are worked out again.
_WITH_TRANSCRIPTS = 3  # The newest runs carry their transcripts on the page.


def build_dashboard(target: Path | None = None) -> Path:
    """Write one page that shows every saved run: scores with intervals, sections, tasks, checks,
    cost and time, the trend across runs, and transcripts of the newest runs. Open it in a browser."""
    runs = []
    ids = list_runs()
    for position, run_id in enumerate(ids):
        report = read_report(run_id, _REPORT_VERSION)
        if report is None:
            report = run_data(read_manifest(run_id), read_trials(run_id), transcripts=True)
            write_report(run_id, _REPORT_VERSION, report)
        if position < len(ids) - _WITH_TRANSCRIPTS:
            report = {**report, "transcripts": {}}  # Older runs: numbers only, to keep the page small.
        runs.append(report)
    page = (Path(__file__).parent / "dashboard.html").read_text()
    # "</" must not appear inside the data, or the browser would end the script block early.
    data = json.dumps({"runs": runs}, ensure_ascii=False).replace("</", "<\\/")
    target = target or settings.runs_dir / "dashboard.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(page.replace("__DATA__", data))
    return target


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="npm run eval --", description="Run and compare evals of the Charm agent.")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run a suite against the agent")
    run.add_argument("suite", nargs="?", help="suite name, or a path to a .jsonl file")
    run.add_argument("--trials", type=int, default=1, help="times to run each task (default 1)")
    run.add_argument("--concurrency", type=int, default=4, help="trials running at once (default 4)")
    run.add_argument("--timeout", type=float, default=600, help="seconds allowed per trial (default 600); a trial that runs out is a fail")
    run.add_argument("--retries", type=int, default=1, help="extra attempts for a trial that errors (default 1)")
    run.add_argument("--model", help="agent model, e.g. anthropic:claude-opus-5-5 (default: .env.local)")
    run.add_argument("--system-prompt-file", type=Path, help="file holding the agent's system prompt")
    run.add_argument("--no-accounts", action="store_true", help="leave out mail, calendar, Drive, notes and LinkedIn (default: readable, with every send, change and delete contained)")
    run.add_argument("--label", default="", help="short name added to the run id")
    run.add_argument("--task", action="append", default=[], help="run only this task id (repeatable)")
    run.add_argument("--tag", action="append", default=[], help="run only tasks with this tag (repeatable)")
    run.add_argument("--resume", metavar="RUN", help="finish an earlier run: redo its errored and unrun trials")
    run.add_argument("--min-score", type=float, help="exit 1 if the score is below this fraction, e.g. 0.9")

    report = commands.add_parser("report", help="show one run's results")
    report.add_argument("run", nargs="?", default="latest")
    report.add_argument("--task", help="print every transcript of this task")
    report.add_argument("--failures", action="store_true", help="print the transcript of every trial that did not pass")

    diff = commands.add_parser("compare", help="compare two runs: B minus A")
    diff.add_argument("a")
    diff.add_argument("b")

    commands.add_parser("list", help="list runs, oldest first")
    board = commands.add_parser("dashboard", help="write one web page showing every run")
    board.add_argument("--out", type=Path, help="where to write it (default: the runs folder, dashboard.html)")
    check = commands.add_parser("validate", help="check suite files without running them")
    check.add_argument("suite", nargs="*", help="default: every suite")
    return parser


def _run(args: argparse.Namespace, backend: Backend | None) -> int:
    if bool(args.suite) == bool(args.resume):
        raise EvalError("give a suite, or --resume RUN, not both")
    if backend is None:
        prompt = args.system_prompt_file.read_text() if args.system_prompt_file else None
        backend = agent_backend(args.model, prompt, accounts=not args.no_accounts)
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
    print(f"dashboard: {build_dashboard()}", file=sys.stderr)
    if summary["errors"] or summary["missing"]:
        return 2
    if manifest.get("suite_kind") == "regression" and summary["failed"]:
        return 1
    if args.min_score is not None and (summary["score"] is None or summary["score"] < args.min_score):
        return 1
    return 0


def main(argv: list[str] | None = None, backend: Backend | None = None) -> int:
    """backend is for tests. The command line always uses the real agent."""
    args = _parser().parse_args(argv)
    try:
        if args.command == "run":
            return _run(args, backend)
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
        elif args.command == "dashboard":
            print(f"wrote {build_dashboard(args.out)}")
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
