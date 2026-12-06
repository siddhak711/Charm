"""Custom tools for the agent. Add a function here and list it in TOOLS.

A tool whose name is in NEEDS_APPROVAL pauses until the user approves it.
"""

import os
from datetime import datetime, timezone

from ..providers import vault_entries
from .vault import SECRET_TOOL, VaultError, check_request, find_secret


def current_time() -> str:
    """Return the current date and time, ISO 8601 with its UTC offset."""
    # Evals set CHARM_AGENT_NOW so a task can take place on a chosen day.
    pinned = os.environ.get("CHARM_AGENT_NOW")
    return pinned or datetime.now(timezone.utc).isoformat(timespec="seconds")


def approval_test(note: str) -> str:
    """Do nothing except confirm that the approval step works. Call only when the user asks to test approvals."""
    return f"Approved and ran. Note: {note}"


def request_secret(label: str, kind: str, domain: str) -> str:
    """Ask the user to type a password or API key into Charm's secure vault form.

    Use this whenever a task needs a secret that is not saved yet, right away: the user gets a popup,
    so do not ask first. Never ask for one in chat. The turn pauses until
    the user saves or declines. You never see the value: you get back a vault entry id.

    label: a short name the user will recognise, like "GitHub login".
    kind: "password", "api_key", or "other". Card numbers are not accepted.
    domain: the one site the secret is for, like "github.com". It can only ever be used there.
    """
    # Runs after the user has answered the form. The value went straight to the vault.
    try:
        label, _, site = check_request(label, kind, domain)
    except VaultError as error:
        return f"Not saved. {error}"
    entry = find_secret(label, site)
    if entry is None:
        return "Not saved. The user did not enter a value."
    return f"Saved as vault entry {entry['id']}. It can be used on {entry['domain']} only."


def list_secrets() -> str:
    """List what is saved in the vault: id, label, kind, site, and username. Values are never shown."""
    entries = vault_entries()
    if not entries:
        return "The vault is empty."
    return "\n".join(
        f"{e['id']}: {e['label']} ({e['kind']}) for {e['domain']}" + (f", username {e['username']}" if e["username"] else "")
        for e in entries
    )


assert request_secret.__name__ == SECRET_TOOL

TOOLS = [current_time, approval_test, request_secret, list_secrets]
NEEDS_APPROVAL = {"approval_test", SECRET_TOOL}
