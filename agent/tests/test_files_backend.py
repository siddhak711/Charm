"""Offline tests for the files folder backend and the Drive tool guards.

Run: python3 -m unittest discover -s tests -t .
"""

import base64
import io
import json
import os
import tempfile
import unittest
from types import SimpleNamespace

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    from charm_agent.providers import drive
    from charm_agent.service.files import FilesFolder
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


def one_page_pdf() -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    held = io.BytesIO()
    writer.write(held)
    return held.getvalue()


class Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.files = FilesFolder(root_dir=self.root, virtual_mode=True)

    def test_pdf_reads_as_text(self):
        with open(f"{self.root}/a.pdf", "wb") as f:
            f.write(one_page_pdf())
        result = self.files.read("/a.pdf")
        self.assertIsNone(result.error)
        self.assertEqual(result.file_data["encoding"], "utf-8")
        self.assertIn("page 1 of 1", result.file_data["content"])

    def test_image_gives_a_note_not_bytes(self):
        with open(f"{self.root}/shot.jpg", "wb") as f:
            f.write(b"\xff\xd8\xff" + b"x" * 50)
        result = self.files.read("/shot.jpg")
        self.assertIsNone(result.file_data)
        self.assertIn("cannot show it", result.error)

    def test_write_refuses_to_replace_content(self):
        self.assertIsNone(self.files.write("/n.md", "first").error)
        refused = self.files.write("/n.md", "second")
        self.assertIn("already exists", refused.error)
        with open(f"{self.root}/n.md") as f:
            self.assertEqual(f.read(), "first")

    def test_write_fills_an_empty_file(self):
        open(f"{self.root}/empty.md", "w").close()
        self.assertIsNone(self.files.write("/empty.md", "now").error)

    def test_large_results_are_laid_out_and_blobs_cut(self):
        blob = base64.b64encode(bytes(range(256)) * 10).decode()
        dump = json.dumps({"data": {"subject": "Fall Registration", "attachment": blob}})
        self.assertIsNone(self.files.write("/large_tool_results/call-1", dump).error)
        text = self.files.read("/large_tool_results/call-1").file_data["content"]
        self.assertIn('"subject": "Fall Registration",', text)
        self.assertNotIn(blob, text)
        self.assertIn("encoded binary data left out", text)

    def test_old_large_results_are_cleaned_on_read(self):
        os.makedirs(f"{self.root}/large_tool_results")
        blob = "A" * 1000
        with open(f"{self.root}/large_tool_results/old", "w") as f:
            f.write(f"head {blob} tail")
        text = self.files.read("/large_tool_results/old").file_data["content"]
        self.assertNotIn(blob, text)
        self.assertIn("tail", text)


class DriveGuards(unittest.TestCase):
    def tool(self, name, answers):
        calls = []

        def run(**kwargs):
            calls.append(kwargs)
            return answers[len(calls) - 1]

        return SimpleNamespace(name=name, func=run), calls

    def test_empty_folder_listing_retries_across_shared_drives(self):
        empty = json.dumps({"data": {"files": [], "message": "try adding 'driveId'"}, "successful": True})
        found = {"data": {"files": [{"id": "f1"}]}, "successful": True}
        tool, calls = self.tool("GOOGLEDRIVE_FIND_FILE", [empty, found])
        drive._list_shared_drives_too(tool)
        self.assertEqual(tool.func(folder_id="F"), found)
        self.assertEqual(calls[1], {"folder_id": "F", "corpora": "allDrives"})

    def test_still_empty_says_so_without_the_driveid_hint(self):
        empty = {"data": {"files": [], "message": "try adding 'driveId'"}, "successful": True}
        tool, _ = self.tool("GOOGLEDRIVE_FIND_FILE", [empty, empty])
        drive._list_shared_drives_too(tool)
        self.assertEqual(tool.func(folder_id="F")["data"]["message"], drive.EMPTY_FOLDER)

    def test_search_without_folder_is_untouched(self):
        tool, calls = self.tool("GOOGLEDRIVE_FIND_FILE", [{"data": {"files": []}, "successful": True}])
        drive._list_shared_drives_too(tool)
        tool.func(q="name contains 'x'")
        self.assertEqual(len(calls), 1)

    def test_docs_tool_on_a_spreadsheet_names_the_right_tool(self):
        failed = {"data": {"message": "Failed to retrieve document. Status: INVALID_ARGUMENT."}, "successful": False}
        tool, _ = self.tool("GOOGLEDOCS_GET_DOCUMENT_PLAINTEXT", [failed])
        drive._explain_not_a_doc(tool)
        self.assertIn("GOOGLEDRIVE_DOWNLOAD_FILE", tool.func(document_id="x"))


if __name__ == "__main__":
    unittest.main()
