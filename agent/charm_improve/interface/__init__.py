"""Layer 7: interface. The command line. Imports: runtime."""

import argparse
import sys

from ..runtime import ImproveError, Issue, discover, find_issue, load_issues, propose, ranked, settings


def _line(issue: Issue) -> str:
    return f"{issue['id']}  x{issue['count']:<3} {issue['title']}"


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
    write = commands.add_parser("propose", help="write a proposed harness change for one issue")
    write.add_argument("issue_id")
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
        elif args.command == "propose":
            print(f"Proposal written: {propose(args.issue_id)}")
    except ImproveError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


__all__ = ["main"]
