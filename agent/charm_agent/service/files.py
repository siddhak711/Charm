"""The files folder as the built-in file tools see it, with three guards the stock backend lacks:

- read_file on a PDF gives its text, and on an image or other binary file a short note. Never raw
  bytes: a picture or file block in a tool result makes the model call fail and ends the turn.
- write_file never replaces a file that already holds something. The agent edits it, or deletes it
  first (which asks the user).
- A large tool result saved under /large_tool_results/ is kept readable: JSON is laid out one field
  per line so grep finds single lines, and long base64 blobs (attachments, images) are cut out.
"""

import json
import re
from pathlib import Path

from deepagents.backends import FilesystemBackend
from deepagents.backends.protocol import FileData, ReadResult, WriteResult
from deepagents.backends.utils import _get_backend_read_file_type, slice_read_response

from ..providers import pdf_text

LARGE_RESULTS = "/large_tool_results/"
_BLOB = re.compile(r"[A-Za-z0-9+/_-]{400,}={0,2}")


def readable_dump(content: str) -> str:
    """A saved tool result, laid out for reading and grep, with binary blobs left out."""
    try:
        content = json.dumps(json.loads(content), indent=1, ensure_ascii=False)
    except ValueError:
        pass
    return _BLOB.sub(lambda found: f"[{len(found.group())} characters of encoded binary data left out]", content)


class FilesFolder(FilesystemBackend):
    def read(self, file_path: str, offset: int = 0, limit: int = 2000) -> ReadResult:
        kind = _get_backend_read_file_type(file_path)
        if kind == "text":
            result = super().read(file_path, offset, limit)
            if file_path.startswith(LARGE_RESULTS) and result.file_data and _BLOB.search(result.file_data["content"]):
                # Older dumps were saved before readable_dump existed.
                whole = super().read(file_path, 0, 10**9)
                if whole.file_data:
                    return slice_read_response(FileData(content=readable_dump(whole.file_data["content"]), encoding="utf-8"), offset, limit)
            return result
        try:
            target = self._resolve_path(file_path)
        except (OSError, RuntimeError, ValueError) as error:
            return ReadResult(error=f"Error reading file '{file_path}': {error}")
        if not target.is_file():
            return ReadResult(error=f"File '{file_path}' not found")
        if Path(file_path).suffix.lower() == ".pdf":
            try:
                text = pdf_text(target.read_bytes())
            except Exception as error:  # Boundary: any file a user may hand over.
                return ReadResult(error=f"Could not read the PDF '{file_path}': {error}")
            return slice_read_response(FileData(content=text, encoding="utf-8"), offset, limit)
        return ReadResult(
            error=(
                f"'{file_path}' is a {kind} file, not text, so read_file cannot show it. Do not read it again. "
                "Work from its name, or ask the user what it shows."
            )
        )

    def write(self, file_path: str, content: str) -> WriteResult:
        if file_path.startswith(LARGE_RESULTS):
            return super().write(file_path, readable_dump(content))
        try:
            target = self._resolve_path(file_path)
        except (OSError, RuntimeError, ValueError) as error:
            return WriteResult(error=f"Error writing file '{file_path}': {error}")
        if target.is_file() and target.stat().st_size > 0:
            return WriteResult(
                error=(
                    f"'{file_path}' already exists and holds content, so write_file did not replace it. To change it, "
                    "use edit_file. To save something new, pick another name. Only if the user asked to replace the "
                    "whole file: delete it first, then write it again."
                )
            )
        return super().write(file_path, content)
