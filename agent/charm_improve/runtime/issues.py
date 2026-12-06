"""Finding one issue by id. Imports: service."""

from ..service import ImproveError, Issue, load_issues, ranked


def find_issue(issue_id: str) -> Issue:
    issues = load_issues()
    match = next((i for i in issues if i["id"].lower() == issue_id.lower()), None)
    if match is None:
        known = ", ".join(i["id"] for i in ranked(issues)) or "none yet: run discover first"
        raise ImproveError(f"no issue {issue_id!r}. Known issues: {known}")
    return match


__all__ = ["find_issue"]
