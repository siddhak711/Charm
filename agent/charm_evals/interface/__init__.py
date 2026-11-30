"""Layer 7: interface. The command line. Imports: runtime."""

import argparse
import asyncio
import sys
from pathlib import Path

from ..runtime import (
    Backend,
    Comparison,
    EvalError,
    Manifest,
    RunOptions,
    Summary,
    Trial,
    agent_backend,
    compare,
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


def _range(ci: tuple[float, float] | None, signed: bool = False) -> str:
    if ci is None:
        return "95% interval: n/a (needs 2+ cases)"
    sign = "+" if signed else ""
    return f"95% interval {100 * ci[0]:{sign}.1f} to {100 * ci[1]:{sign}.1f}"


def _load(ref: str) -> tuple[Manifest, list[Trial], Summary]:
    manifest = read_manifest(resolve_run(ref))
    trials = read_trials(manifest["run_id"])
    return manifest, trials, summarize(trials, manifest["case_ids"], manifest["trials"])


def render_report(manifest: Manifest, trials: list[Trial], summary: Summary) -> str:
    backend = manifest["backend"]
    lines = [
        f"run     {manifest['run_id']}",
        f"suite   {manifest['suite']}  ({len(manifest['case_ids'])} cases x {manifest['trials']} trial(s))",
        f"model   {backend.get('model')}",
        f"commit  {(backend.get('git_sha') or 'unknown')[:10]}{' + uncommitted changes' if backend.get('git_dirty') else ''}",
        "",
        f"score   {_pct(summary['score'])}  ({_range(summary['ci95'])})",
        f"trials  {summary['passed']} pass, {summary['failed']} fail, {summary['errors']} error, {summary['missing']} not run",
        f"tokens  {summary['input_tokens']} in, {summary['output_tokens']} out",
    ]
    if summary["mean_seconds"] is not None:
        lines.append(f"time    {summary['mean_seconds']:.1f}s mean per trial")
    if summary["errors"] or summary["missing"]:
        lines.append(f"INCOMPLETE: the score leaves out errored and unrun trials. Finish with: run --resume {manifest['run_id']}")
    bad = [c for c in summary["cases"] if c["failed"] or c["errors"]]
    if bad:
        lines += ["", "cases not fully passing:"]
    for case in bad:
        lines.append(f"  {case['case_id']}: {case['passed']} pass, {case['failed']} fail, {case['errors']} error")
        mine = [t for t in trials if t["case_id"] == case["case_id"] and t["status"] != "pass"]
        reasons = {t["error"] or "; ".join(f"{c['type']}: {c['detail']}" for c in t["checks"] if not c["passed"]) for t in mine}
        lines += [f"    - {reason[:300]}" for reason in sorted(reasons)]
    return "\n".join(lines)


def render_case(trials: list[Trial], case_id: str) -> str:
    mine = sorted((t for t in trials if t["case_id"] == case_id), key=lambda t: t["trial"])
    if not mine:
        raise EvalError(f'no trials for case "{case_id}" in this run')
    lines: list[str] = []
    for trial in mine:
        lines += [f"=== {case_id} trial {trial['trial']}: {trial['status'].upper()} ({trial['seconds']}s)"]
        if trial["error"]:
            lines.append(f"error: {trial['error']}")
        lines += [f"[{'ok' if c['passed'] else 'FAIL'}] {c['type']}: {c['detail']}" for c in trial["checks"]]
        lines += [transcript(trial["turns"]), ""]
    return "\n".join(lines)


def render_comparison(a: Manifest, b: Manifest, result: Comparison) -> str:
    lines = [
        f"A  {a['run_id']}  {a['backend'].get('model')}",
        f"B  {b['run_id']}  {b['backend'].get('model')}",
        "",
        f"shared cases  {result['shared']}",
        f"score         A {_pct(result['score_a'])}  B {_pct(result['score_b'])}",
    ]
    if result["delta"] is not None:
        lines.append(f"B minus A     {100 * result['delta']:+.1f} points  ({_range(result['ci95'], signed=True)})")
    lines.append(f"verdict       {result['verdict']}")
    if a["suite_sha256"] != b["suite_sha256"]:
        lines.append("WARNING: the two runs used different suite files. Only cases with the same id are compared.")
    for name, ids in (("A", result["only_a"]), ("B", result["only_b"])):
        if ids:
            lines.append(f"only scored in {name}: {', '.join(ids)}")
    if result["changed"]:
        lines += ["", "cases that moved:"]
        lines += [f"  {c['case_id']}: {_pct(c['a'])} -> {_pct(c['b'])}" for c in result["changed"]]
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="npm run eval --", description="Run and compare evals of the Charm agent.")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run a suite against the agent")
    run.add_argument("suite", nargs="?", help="suite name, or a path to a .jsonl file")
    run.add_argument("--trials", type=int, default=1, help="times to run each case (default 1)")
    run.add_argument("--concurrency", type=int, default=4, help="trials running at once (default 4)")
    run.add_argument("--timeout", type=float, default=300, help="seconds allowed per trial (default 300)")
    run.add_argument("--retries", type=int, default=1, help="extra attempts for a trial that errors (default 1)")
    run.add_argument("--model", help="agent model, e.g. anthropic:claude-opus-5-5 (default: .env.local)")
    run.add_argument("--system-prompt-file", type=Path, help="file holding the agent's system prompt")
    run.add_argument("--label", default="", help="short name added to the run id")
    run.add_argument("--case", action="append", default=[], help="run only this case id (repeatable)")
    run.add_argument("--tag", action="append", default=[], help="run only cases with this tag (repeatable)")
    run.add_argument("--resume", metavar="RUN", help="finish an earlier run: redo its errored and unrun trials")
    run.add_argument("--min-score", type=float, help="exit 1 if the score is below this fraction, e.g. 0.9")

    report = commands.add_parser("report", help="show one run's results")
    report.add_argument("run", nargs="?", default="latest")
    report.add_argument("--case", help="print every transcript of this case")

    diff = commands.add_parser("compare", help="compare two runs: B minus A")
    diff.add_argument("a")
    diff.add_argument("b")

    commands.add_parser("list", help="list runs, oldest first")
    check = commands.add_parser("validate", help="check suite files without running them")
    check.add_argument("suite", nargs="*", help="default: every suite")
    return parser


def _run(args: argparse.Namespace, backend: Backend | None) -> int:
    if bool(args.suite) == bool(args.resume):
        raise EvalError("give a suite, or --resume RUN, not both")
    if backend is None:
        prompt = args.system_prompt_file.read_text() if args.system_prompt_file else None
        backend = agent_backend(args.model, prompt)
    options = RunOptions(
        suite=args.suite or "",
        trials=args.trials,
        concurrency=args.concurrency,
        timeout=args.timeout,
        retries=args.retries,
        label=args.label,
        case_ids=tuple(args.case),
        tags=tuple(args.tag),
        resume=args.resume,
    )

    def progress(trial: Trial, done: int, total: int) -> None:
        note = f"  {trial['error']}" if trial["error"] else ""
        print(f"[{done}/{total}] {trial['status']:5} {trial['case_id']} #{trial['trial']} {trial['seconds']}s{note}", file=sys.stderr)

    run_id = asyncio.run(run_suite(options, backend, progress))
    manifest, trials, summary = _load(run_id)
    print(render_report(manifest, trials, summary))
    if summary["errors"] or summary["missing"]:
        return 2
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
            print(render_case(trials, args.case) if args.case else render_report(manifest, trials, summary))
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
                print(f"{suite.name}: {len(suite.cases)} cases ok")
    except EvalError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


__all__ = ["main"]
