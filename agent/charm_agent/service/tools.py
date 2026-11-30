"""Custom tools for the agent. Add a function here and list it in TOOLS.

A tool whose name is in NEEDS_APPROVAL pauses until the user approves it.
"""

import os
from datetime import datetime, timezone


def current_time() -> str:
    """Return the current date and time, ISO 8601 with its UTC offset."""
    # Evals set CHARM_AGENT_NOW so a task can take place on a chosen day.
    pinned = os.environ.get("CHARM_AGENT_NOW")
    return pinned or datetime.now(timezone.utc).isoformat(timespec="seconds")


def approval_test(note: str) -> str:
    """Do nothing except confirm that the approval step works. Call only when the user asks to test approvals."""
    return f"Approved and ran. Note: {note}"


TOOLS = [current_time, approval_test]
NEEDS_APPROVAL = {"approval_test"}
