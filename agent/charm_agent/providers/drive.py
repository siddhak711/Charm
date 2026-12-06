"""Google Drive and Google Docs through Composio. One Composio account (ours); each user links their own Google."""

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


def drive_tools() -> list[Any]:
    """The Drive and Docs tools, acting as the configured user. Empty without a Composio key."""
    return _composio.tools(DRIVE_TOOLS)


def drive_connected() -> bool:
    """Drive and Docs are separate Composio toolkits; both need a linked account."""
    return all(_composio.connected(toolkit) for toolkit in DRIVE_TOOLKITS)


def drive_connect_url() -> str:
    """A Google sign-in link for the first of Drive and Docs that is not linked yet."""
    missing = next((t for t in DRIVE_TOOLKITS if not _composio.connected(t)), DRIVE_TOOLKITS[0])
    return _composio.connect_url(missing)
