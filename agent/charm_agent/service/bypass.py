"""Bypass mode: which approvals still wait for the user when it is on. Imports: providers.

With bypass mode on, an approval answers itself unless it sends an email or a message, hands in
coursework, or asks for a secret (a form the user fills in, so nothing can answer it for them).
"""

import json
from typing import Any

from ..providers import GMAIL_NEEDS_APPROVAL, browser_confirm_problem, browser_page_url, hard_stop, is_coursework
from .vault import SECRET_TOOL, VaultError, check_request

# LinkedIn tools that send a message to someone.
_LINKEDIN_SENDS = {"send_message", "reply_to_conversation"}
# Calendar tools that email the guests when the event has any.
_CALENDAR_INVITES = {"GOOGLECALENDAR_CREATE_EVENT", "GOOGLECALENDAR_PATCH_EVENT"}
_DRIVE_PUTS = {"GOOGLEDRIVE_CREATE_FILE_FROM_TEXT", "GOOGLEDRIVE_EDIT_FILE"}


def _args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def asks_anyway(name: str, raw_args: Any, thread_id: str) -> str | None:
    """Why this approval waits for the user even in bypass mode, or None if it may answer itself. thread_id is
    the chat asking: a browser action is judged by the page in that chat's own tab."""
    if name == SECRET_TOOL:
        return "it asks the user to type a secret"
    if name in GMAIL_NEEDS_APPROVAL or name in _LINKEDIN_SENDS:
        return "it sends a message"
    args = _args(raw_args)
    if name in _CALENDAR_INVITES and args.get("attendees"):
        return "it emails the event's guests"
    if name in _DRIVE_PUTS:
        # Graded work in Drive is where an instructor can see it: that is handing it in.
        said = f"{args.get('file_name', '')} {str(args.get('text_content') or args.get('content') or '')[:2000]}"
        return "it puts coursework where an instructor may see it" if is_coursework(said) else None
    if name == "browser_confirm_action":
        said = f"{args.get('description', '')} {args.get('label', '')}"
        return hard_stop(said, str(args.get("url") or "") or browser_page_url(thread_id))
    return None


async def approval_problem(name: str, raw_args: Any, thread_id: str) -> str:
    """Why this approval request cannot work as given, so the user is not asked to approve it: "" if it can.
    A broken call answers itself as rejected, with this reason, and the agent fixes its call."""
    args = _args(raw_args)
    if name == SECRET_TOOL:
        try:
            check_request(*(str(args.get(key) or "") for key in ("label", "kind", "domain")))
        except VaultError as error:
            return f"Error: not asked. {error}"
        return ""
    if name == "browser_confirm_action":
        return await browser_confirm_problem(thread_id, args)
    return ""
