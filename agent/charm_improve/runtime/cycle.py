"""The whole loop for the issues most seen: replay, propose, promote. Imports: service.

An issue is worked one level at a time until the user's whole task gets done. Level 1 is the
earliest point its chats went wrong. Once a fix for a level goes live, the whole chats are
replayed on the new harness: if the task now gets done the issue is promoted (fixed); if not,
the earliest point it now goes wrong becomes the next level, worked the same way. Each level
gets its own attempts; the budget stops new work at any step, and the next cycle resumes.

Every step that costs money is the evals command line or the review model. A promote happens only
inside the evals gate, which also needs CHARM_SELF_IMPROVE=1; this module never promotes."""

from collections.abc import Callable
from dataclasses import dataclass

from ..service import (
    OPEN,
    Evals,
    ImproveError,
    Issue,
    LiveModel,
    Model,
    add_cost,
    confirmed,
    evals_json,
    issues_path,
    load_issues,
    ranked,
    run_evals,
    save_issue,
    save_report,
    spent_in,
    status_of,
)
from .issues import find_issue
from .propose import propose

DONE = ("promoted", "held", "needs_you", "unreplayable")  # An issue in one of these is left to a person, or finished.
RERUN = ("unverified", "flaky", "false_alarm")  # Looked at, with nothing to fix. Picked again only by name.


@dataclass
class Budget:
    limit: float
    spent: float = 0.0
    unpriced: int = 0  # Steps that gave no price: not counted in spent.

    @property
    def reached(self) -> bool:
        return self.spent >= self.limit

    def charge(self, issue: Issue, usd: float | None) -> None:
        add_cost(issue, usd)
        if usd is None:
            self.unpriced += 1
        else:
            self.spent += usd


class _Stop(Exception):
    """The budget is reached: no new work."""


def _next_step(issue: Issue, attempts: int) -> str:
    status = status_of(issue)
    if status in DONE:
        return f"leave ({status})"
    if issue.get("task_check"):
        return f"replay the whole chats on the new harness; if the task still fails, build level {issue.get('level', 1) + 1} and work it"
    if not issue.get("scenarios"):
        return "replay the issue, then propose and promote up to {n} change(s)".format(n=attempts)
    if status in ("rebuilt", *RERUN) or any(not s["verdict"] for s in issue["scenarios"]):
        return "replay its scenarios, then propose and promote if it fails"
    return f"propose and promote (attempt {len(issue.get('attempts', [])) + 1} of {attempts})"


def _work(issue: Issue, model: Callable[[], Model], evals: Evals, budget: Budget, attempts: int, say: Callable[[str], None], promoted: list[str]) -> None:
    def step(args: list[str], ok: tuple[int, ...] = (0,)) -> dict:
        if budget.reached:
            raise _Stop
        answer = evals_json(evals, args, ok)
        budget.charge(issue, spent_in(answer))
        return answer

    def finish(status: str, note: str = "") -> None:
        issue["status"], issue["note"] = status, note  # type: ignore[typeddict-item]
        save_issue(issue)
        say(f"  {issue['id']}: {status}" + (f" - {note}" if note else ""))

    while True:
        if issue.get("task_check"):
            if not _climb(issue, step, finish):
                return
        _level(issue, model, evals, budget, attempts, say, promoted, step, finish)
        if not issue.get("task_check"):
            return


def _climb(issue: Issue, step: Callable[..., dict], finish: Callable[..., None]) -> bool:
    """A level's fix is live: replay the whole chats. True when the next level is ready to work."""
    level = issue.get("level", 1) + 1
    answer = step(["replay", issue["id"], "--next-level", str(level), "--issues", str(issues_path())])
    if answer.get("accomplished") is True:
        issue["task_check"] = False
        finish("promoted", f"the whole task now gets done, after {len(issue.get('levels', []))} level(s)")
        return False
    if answer.get("accomplished") is None:  # Stays due: cycle --issue checks again.
        status = "flaky" if "only sometimes" in str(answer.get("reason", "")) else "unverified"
        finish(status, f"level {level - 1} is fixed, but cannot tell whether the whole task gets done: {answer.get('reason') or 'no verdict'}")
        return False
    issue["task_check"] = False
    if not answer.get("kept"):
        reasons = "; ".join(f"{s['trace_id']}: {s['reason']}" for s in answer.get("skipped", [])[:3])
        finish("needs_you", f"the whole task still fails after level {level - 1}, and no scenario could be built for the next step: {reasons or 'none kept'}")
        return False
    issue["level"], issue["scenarios"], issue["attempts"] = level, [{"id": i, "verdict": ""} for i in answer["kept"]], []
    finish("rebuilt", f"the whole task still fails; level {level}: {len(answer['kept'])} scenario(s) for where it now goes wrong")
    return True


def _level(issue: Issue, model: Callable[[], Model], evals: Evals, budget: Budget, attempts: int, say: Callable[[str], None], promoted: list[str], step: Callable[..., dict], finish: Callable[..., None]) -> None:
    """Work the current level: replay, then propose and promote. A promote sets task_check."""
    if not issue.get("scenarios"):
        built = step(["replay", "--build-only", issue["id"], "--issues", str(issues_path())], ok=(0, 1))
        if not built.get("kept"):
            reasons = "; ".join(f"{s['trace_id']}: {s['reason']}" for s in built.get("skipped", [])[:3])
            return finish("unreplayable", reasons or "no scenario could be built")
        issue["scenarios"] = [{"id": i, "verdict": ""} for i in built["kept"]]
        finish("rebuilt", f"{len(built['kept'])} scenario(s)")
    if status_of(issue) != "confirmed" and (status_of(issue) in ("rebuilt", "new", *RERUN) or any(not s["verdict"] for s in issue["scenarios"])):
        report = step(["replay", *[a for s in issue["scenarios"] for a in ("--scenario", s["id"])]])
        said = {s["task_id"]: s["verdict"] for s in report.get("scenarios", [])}
        issue["scenarios"] = [{"id": s["id"], "verdict": said.get(s["id"], "")} for s in issue["scenarios"]]
        verdicts = {s["verdict"] for s in issue["scenarios"]}
        if "confirmed" in verdicts:
            finish("confirmed", f"{len(confirmed(issue))} of {len(issue['scenarios'])} scenario(s) fail")
        else:
            for status, note in (
                ("flaky", "fails only sometimes, so no change is proposed"),
                ("unverified", "did not fail, and the director is not certified: certify the director (npm run eval -- director exam)"),
                ("false_alarm", "did not fail on replay"),
            ):
                if status in verdicts:
                    return finish(status, note)
            return finish("unverified", "replay gave no verdict")

    origin = confirmed(issue)
    issue.setdefault("attempts", [])
    while len(issue["attempts"]) < attempts:
        if budget.reached:
            raise _Stop
        issue["status"] = "proposing"
        save_issue(issue)
        made = model()
        before = getattr(made, "usd", None)
        try:
            proposal = propose(issue["id"], made, evals, origin=origin)
        except ImproveError as error:
            return finish("needs_you", f"could not write a change: {error}")
        after = getattr(made, "usd", None)
        budget.charge(issue, after - before if isinstance(before, float) and isinstance(after, float) else None)
        attempt = {"change": str(proposal["change"])}
        if proposal["errors"]:
            issue["attempts"].append({**attempt, "decision": "invalid", "errors": proposal["errors"]})
            say(f"  {issue['id']}: attempt {proposal['attempt']} refused before any test: {proposal['errors'][0]}")
            save_issue(issue)
            continue
        try:
            report = step(["promote", str(proposal["change"])], ok=(0, 1, 3))
        except ImproveError as error:
            issue["attempts"].append({**attempt, "decision": "invalid", "errors": [str(error)]})
            say(f"  {issue['id']}: attempt {proposal['attempt']} could not be replayed: {error}")
            save_issue(issue)
            continue
        saved = save_report(issue["id"], proposal["attempt"], report)
        decision = str(report.get("decision", "reject"))
        issue["attempts"].append({**attempt, "report": str(saved), "decision": decision})
        say(f"  {issue['id']}: attempt {proposal['attempt']} -> {decision}")
        if decision == "promote":
            if report.get("promoted"):
                version = str(report.get("candidate_version", ""))
                promoted.append(version)
                level = issue.get("level", 1)
                issue["levels"] = [*issue.get("levels", []), {"level": level, "scenarios": [s["id"] for s in issue["scenarios"]], "attempts": len(issue["attempts"]), "version": version}]
                issue["level"], issue["task_check"] = level, True
                return finish("next_level", f"level {level} fixed in harness {version}; next, replay the whole chats to see if the task gets done")
            return finish("held", f"passed the gate but was not promoted: CHARM_SELF_IMPROVE is not 1. Promote with: npm run eval -- promote --held {report.get('id')}")
        if decision == "held":
            return finish("held", "; ".join(report.get("reasons", [])) + f". Review it, then: npm run eval -- promote --held {report.get('id')} --approve")
    finish("needs_you", f"{attempts} attempt(s) did not pass the gate")


def cycle(
    model: Model | None = None,
    evals: Evals | None = None,
    issue_id: str | None = None,
    limit: int | None = None,
    budget: float = 10.0,
    attempts: int = 3,
    dry_run: bool = False,
    say: Callable[[str], None] = lambda line: None,
) -> dict:
    """Run the loop for the most-seen open issues (or the one named). Stops starting new work once
    the budget is spent. Returns {"issues": ids worked, "stopped": reason or "", "spent", "unpriced",
    "promoted": versions now live}."""
    evals = evals or run_evals
    if issue_id:
        chosen = [find_issue(issue_id)]
    else:
        chosen = [i for i in ranked(load_issues()) if i["count"] and status_of(i) in OPEN][:limit]
    if not chosen:
        say("Nothing to do: no open issues. Run discover first.")
    held = Budget(budget)
    result: dict = {"issues": [], "stopped": "", "spent": 0.0, "unpriced": 0, "promoted": []}
    lazy: list[Model] = []

    def model_now() -> Model:
        if not lazy:
            lazy.append(model or LiveModel())
        return lazy[0]

    for issue in chosen:
        if status_of(issue) in DONE:
            say(f"{issue['id']}: {status_of(issue)}; left for a person" if status_of(issue) != "promoted" else f"{issue['id']}: already promoted")
            continue
        say(f"{issue['id']} x{issue['count']} {issue['title']}")
        if dry_run:
            say(f"  would: {_next_step(issue, attempts)}")
            continue
        try:
            _work(issue, model_now, evals, held, attempts, say, result["promoted"])
        except _Stop:
            result["stopped"] = "budget"
            break
        result["issues"].append(issue["id"])
    result["spent"], result["unpriced"] = round(held.spent, 4), held.unpriced
    if result["stopped"]:
        say(f"Budget of ${budget:.2f} reached (spent ${held.spent:.2f}): stopped before starting new work. Run cycle again to continue.")
    if not dry_run and chosen:
        extra = f"; {held.unpriced} step(s) reported no price and are not counted" if held.unpriced else ""
        say(f"Spent ${held.spent:.2f} of ${budget:.2f}{extra}.")
    for version in result["promoted"]:
        say(f"Restart the agent to use version {version}.")
    return result


__all__ = ["cycle"]
