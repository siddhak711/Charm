"""Layer 7: interface. The command line. Imports: runtime."""

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from ..runtime import MEANING, ImproveError, Issue, auto, cycle, discover, find_issue, grouped, load_issues, propose, ranked, reset_issue, settings


def _line(issue: Issue) -> str:
    level = f"  [level {issue['level']}]" if issue.get("level", 1) > 1 or issue.get("levels") else ""
    return f"{issue['id']}  x{issue['count']:<3} {issue['title']}{level}"


def _levels(issue: Issue) -> list[str]:
    """The issue's climb through the user's task, one line per level."""
    if not issue.get("levels") and issue.get("level", 1) == 1:
        return []
    lines = [f"Level {issue.get('level', 1)} now ({issue.get('status', 'new')}). Levels so far:"]
    for done in issue.get("levels", []):
        lines.append(f"  level {done['level']}: fixed in harness {done['version']} after {done['attempts']} attempt(s); scenarios {', '.join(done['scenarios'])}")
    if not issue.get("task_check") and issue.get("status") != "promoted":
        now = ", ".join(s["id"] for s in issue.get("scenarios", [])) or "not built yet"
        lines.append(f"  level {issue.get('level', 1)}: {len(issue.get('attempts', []))} attempt(s) so far; scenarios {now}")
    return lines


def _status(issues: list[Issue]) -> None:
    if not issues:
        print("No issues yet. Run discover.")
    for status, found in grouped(issues):
        print(f"\n{status} ({len(found)}): {MEANING.get(status, '')}")
        for issue in found:
            print(f"  {_line(issue)}" + (f"\n      {issue['note']}" if issue.get("note") else ""))
    if any(i.get("status") == "unverified" for i in issues):
        print("\nSome issues cannot be called false alarms until the director is certified. Certify the director: npm run eval -- director exam")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="improve", description="Find issues in the agent's traces and propose harness changes.")
    commands = parser.add_subparsers(dest="command", required=True)
    find = commands.add_parser("discover", help="read new traces and update the issue list")
    find.add_argument("--source", choices=["all", "live", "eval"], default="all", help="live chats, eval trials, or both (default)")
    find.add_argument("--reread", action="store_true", help="read every trace again, not only new ones")
    find.add_argument("--limit", type=int, help="read at most this many traces")
    commands.add_parser("issues", help="list the issues found so far, most seen first")
    show = commands.add_parser("show", help="one issue with its evidence")
    show.add_argument("issue_id")
    write = commands.add_parser("propose", help="write a proposed harness change for one issue, ready to promote")
    write.add_argument("issue_id")
    write.add_argument("--scenario", action="append", default=[], help="a scenario the change must fix (default: the issue's confirmed ones); repeatable")
    write.add_argument("--feedback", action="append", default=[], type=Path, help="a gate report from an earlier attempt, so this one does not repeat it; repeatable")
    loop = commands.add_parser("cycle", help="run the whole loop on the most-seen open issues: replay, propose, promote")
    loop.add_argument("--issue", help="work only this issue")
    loop.add_argument("--limit", type=int, help="work at most this many issues, most seen first")
    loop.add_argument("--budget", type=float, default=10.0, help="dollars; no new work starts once this is spent (default 10)")
    loop.add_argument("--attempts", type=int, default=3, help="changes to try per issue before it needs you (default 3)")
    loop.add_argument("--dry-run", action="store_true", help="say what would run; run nothing")
    alone = commands.add_parser("auto", help="one scheduled run: read new chats, then work open issues, within a daily spending cap")
    alone.add_argument("--daily-cap", type=float, default=float(os.environ.get("CHARM_IMPROVE_DAILY_CAP", "10")), help="dollars per day across all runs (default 10, or CHARM_IMPROVE_DAILY_CAP)")
    commands.add_parser("status", help="issues by status, what needs you first")
    fresh = commands.add_parser("reset", help="forget the loop's work on an issue (scenarios, attempts, levels) so the next cycle rebuilds it from its chats")
    fresh.add_argument("issue_id")
    serve = commands.add_parser("serve", help="serve the loop to the web app's Harness tab")
    serve.add_argument("--port", type=int, default=int(os.environ.get("CHARM_IMPROVE_PORT", "8124")))
    args = parser.parse_args(argv)

    try:
        if args.command == "discover":
            read, findings, issues = discover(source=args.source, reread=args.reread, limit=args.limit, say=print)
            if not read:
                print(f"No new traces. Live chats: {settings.traces_dir or 'off'}  Eval runs: {settings.eval_runs_dir}")
            else:
                print(f"\nRead {read} trace(s), {len(findings)} finding(s). Issues:")
            for issue in issues:
                print(_line(issue))
        elif args.command == "issues":
            issues = ranked(load_issues())
            print("\n".join(_line(i) for i in issues) if issues else "No issues yet. Run discover.")
        elif args.command == "show":
            issue = find_issue(args.issue_id)
            print(f"{_line(issue)}\n\n{issue['problem']}\n\nWhy it matters: {issue['why_it_matters']}\n")
            for evidence in issue["evidence"]:
                print(f"- [{evidence['trace_id']}] {evidence['quote']}")
            if _levels(issue):
                print("\n" + "\n".join(_levels(issue)))
        elif args.command == "reset":
            issue, removed = reset_issue(args.issue_id)
            print(f"{issue['id']} is new again: the next cycle rebuilds it from its chats.")
            for path in removed:
                print(f"  removed {path}")
        elif args.command == "propose":
            made = propose(args.issue_id, reports=args.feedback, origin=args.scenario or None)
            print(f"Change written: {made['change']}\nFor reading: {made['markdown']}")
            if made["errors"]:
                print("Not fit to promote:\n" + "\n".join(f"- {e}" for e in made["errors"]))
            else:
                print(f"Test it: npm run eval -- promote {made['change']}")
        elif args.command == "cycle":
            cycle(issue_id=args.issue, limit=args.limit, budget=args.budget, attempts=args.attempts, dry_run=args.dry_run, say=print)
        elif args.command == "auto":
            print(f"[{datetime.now().isoformat(timespec='seconds')}] loop run starting")
            auto(daily_cap=args.daily_cap, say=print)
        elif args.command == "status":
            _status(ranked(load_issues()))
        elif args.command == "serve":
            import uvicorn

            uvicorn.run("charm_improve.interface.http:app", host="127.0.0.1", port=args.port)
    except ImproveError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


__all__ = ["main"]
