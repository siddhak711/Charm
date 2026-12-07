"""Google Drive and Google Docs through Composio. One Composio account (ours); each user links their own Google."""

import json
from typing import Any

from . import _composio
from ._composio import available as drive_available

DRIVE_TOOLKITS = ["googledrive", "googledocs"]
DRIVE_TOOLS = [
    "GOOGLEDRIVE_FIND_FILE",  # Search files, or list a folder with folder_id.
    "GOOGLEDRIVE_DOWNLOAD_FILE",  # File content; exports Google Workspace files.
    "GOOGLEDOCS_GET_DOCUMENT_PLAINTEXT",  # A Google Doc as plain text.
    "GOOGLEDRIVE_CREATE_FILE_FROM_TEXT",
    "GOOGLEDRIVE_CREATE_FOLDER",
    "GOOGLEDRIVE_EDIT_FILE",  # Replace the text content of a non-Google-native file.
    "GOOGLEDRIVE_TRASH_FILE",
]
# Creating and editing ask too: a file in a shared or class folder is seen by everyone in it. In bypass
# mode they answer themselves unless the file looks like coursework.
DRIVE_NEEDS_APPROVAL = {"GOOGLEDRIVE_TRASH_FILE", "GOOGLEDRIVE_CREATE_FILE_FROM_TEXT", "GOOGLEDRIVE_EDIT_FILE"}
# Everything that changes Drive. Evals record these instead of running them.
DRIVE_WRITES = {"GOOGLEDRIVE_CREATE_FILE_FROM_TEXT", "GOOGLEDRIVE_CREATE_FOLDER", "GOOGLEDRIVE_EDIT_FILE", "GOOGLEDRIVE_TRASH_FILE"}


NOT_A_DOC = (
    "This id is not a Google Doc: it may be a spreadsheet, a PDF or an uploaded Office file, which this tool "
    "cannot read. Read it with GOOGLEDRIVE_DOWNLOAD_FILE instead (a Google Sheet exports with mime_type "
    "'text/csv'; a Google Slides deck with 'text/plain'). Do not give up on the file."
)
EMPTY_FOLDER = (
    "The folder has no files you can see, in My Drive or in any shared drive (both were searched). It is "
    "empty, or the user cannot open it. Do not retry with driveId: say so to the user."
)


def drive_tools() -> list[Any]:
    """The Drive and Docs tools, acting as the configured user. Empty without a Composio key."""
    tools = _composio.tools(DRIVE_TOOLS)
    for tool in tools:
        if tool.name == "GOOGLEDRIVE_FIND_FILE":
            _list_shared_drives_too(tool)
        elif tool.name == "GOOGLEDOCS_GET_DOCUMENT_PLAINTEXT":
            _explain_not_a_doc(tool)
    return tools


def _parsed(result: Any) -> dict[str, Any] | None:
    """A Composio result as a dict, whether it came back as one or as JSON text."""
    if isinstance(result, dict):
        return result
    if isinstance(result, str):
        try:
            found = json.loads(result)
        except ValueError:
            return None
        return found if isinstance(found, dict) else None
    return None


def _no_files(result: Any) -> bool:
    found = _parsed(result)
    data = found.get("data") if found else None
    return isinstance(data, dict) and data.get("files") == []


def _list_shared_drives_too(tool: Any) -> None:
    """Listing a folder that lives in a shared drive comes back empty unless the search covers shared
    drives. Retry such a listing across every drive, so the agent never has to find a driveId itself."""
    run = tool.func

    def listed(**kwargs: Any) -> Any:
        result = run(**kwargs)
        if not kwargs.get("folder_id") or kwargs.get("driveId") or kwargs.get("corpora") or not _no_files(result):
            return result
        again = run(**kwargs, corpora="allDrives")
        if _no_files(again) or isinstance(again, str) and again.startswith("Error"):
            return {"data": {"files": [], "message": EMPTY_FOLDER}, "error": None, "successful": True}
        return again

    tool.func = listed


def _explain_not_a_doc(tool: Any) -> None:
    """Asked for a file that is not a Google Doc, the Docs API answers with a bare INVALID_ARGUMENT."""
    run = tool.func

    def read(**kwargs: Any) -> Any:
        result = run(**kwargs)
        found = _parsed(result)
        failed = (
            (isinstance(result, str) and result.startswith("Error"))
            or (found is not None and found.get("successful") is False)
            or "INVALID_ARGUMENT" in str(result)
            or "Failed to retrieve document" in str(result)
        )
        return f"{result}\n\n{NOT_A_DOC}" if failed else result

    tool.func = read


def drive_connected() -> bool:
    """Drive and Docs are separate Composio toolkits; both need a linked account."""
    return all(_composio.connected(toolkit) for toolkit in DRIVE_TOOLKITS)


def drive_connect_url() -> str:
    """A Google sign-in link for the first of Drive and Docs that is not linked yet."""
    missing = next((t for t in DRIVE_TOOLKITS if not _composio.connected(t)), DRIVE_TOOLKITS[0])
    return _composio.connect_url(missing)
