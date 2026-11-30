"""Custom tools for the agent. Add a function here and list it in TOOLS.

A tool whose name is in NEEDS_APPROVAL pauses until the user approves it.
"""

from datetime import datetime, timezone


def current_time() -> str:
    """Return the current date and time in UTC, ISO 8601."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def approval_test(note: str) -> str:
    """Do nothing except confirm that the approval step works. Call only when the user asks to test approvals."""
    return f"Approved and ran. Note: {note}"


TOOLS = [current_time, approval_test]
NEEDS_APPROVAL = {"approval_test"}
