"""Finding one issue by id, and setting one back to the start. Imports: service."""

from ..service import ImproveError, Issue, load_issues, ranked, save_issue, scenario_files


def find_issue(issue_id: str) -> Issue:
    issues = load_issues()
    match = next((i for i in issues if i["id"].lower() == issue_id.lower()), None)
    if match is None:
        known = ", ".join(i["id"] for i in ranked(issues)) or "none yet: run discover first"
        raise ImproveError(f"no issue {issue_id!r}. Known issues: {known}")
    return match


def reset_issue(issue_id: str) -> tuple[Issue, list[str]]:
    """Forget the loop's work on an issue so the next cycle rebuilds it from its chats: its
    scenarios (and their files), attempts and levels go, and it is new again. Its evidence and
    what it has cost stay. Returns the issue and the scenario files removed."""
    issue = find_issue(issue_id)
    removed = []
    for path in scenario_files(issue["id"]):
        path.unlink()
        removed.append(str(path))
    for key in ("scenarios", "attempts", "level", "levels", "task_check", "note"):
        issue.pop(key, None)  # type: ignore[misc]
    issue["status"] = "new"
    save_issue(issue)
    return issue, removed


__all__ = ["find_issue", "reset_issue"]
