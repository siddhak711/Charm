"""Offline tests for the document tools: read a PDF, write a PDF, draw a chart. All inside a throwaway files folder.

Writing a PDF prints through Chromium, so those tests are skipped where Chromium is not installed.

Run: python3 -m unittest discover -s tests -t .
"""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    from charm_agent import service
    from tests.fakes import fake_model
    from charm_agent.providers import _files, documents, web
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


def blank_pdf(pages: int) -> bytes:
    """A PDF with empty pages, made without a browser."""
    import io

    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    held = io.BytesIO()
    writer.write(held)
    return held.getvalue()


class InAFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        patch = mock.patch.object(_files, "files_dir", return_value=self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def write_pdf(self, **arguments):
        said = asyncio.run(documents.write_pdf.ainvoke(arguments))
        if "could not start" in said:
            self.skipTest(said)
        return said


class Charts(InAFolder):
    def test_line_and_bar_charts_are_saved_as_pictures(self):
        said = documents.make_chart.invoke(
            {"output": "/figs/growth.png", "kind": "line", "labels": ["0", "1", "2"], "series": {"A": [1, 2, 4], "B": [1, 3, 9]}, "title": "Growth"}
        )
        self.assertIn("Wrote /figs/growth.png", said)
        self.assertEqual((self.root / "figs/growth.png").read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        said = documents.make_chart.invoke({"output": "bars.svg", "kind": "bar", "labels": ["Mon", "Tue"], "series": {"Hours": [2, 3.5]}})
        self.assertIn("Wrote /bars.svg", said)
        self.assertIn("<svg", (self.root / "bars.svg").read_text())

    def test_bad_input_comes_back_as_text(self):
        good = {"output": "/c.png", "kind": "line", "labels": ["a", "b"], "series": {"S": [1, 2]}}
        for change, expect in [
            ({"output": "/../outside.png"}, "not a file inside"),
            ({"output": "/c.gif"}, ".png or .svg"),
            ({"kind": "pie"}, '"line" or "bar"'),
            ({"series": {"S": [1]}}, "1 numbers for 2 labels"),
            ({"series": {f"S{n}": [1, 2] for n in range(9)}}, "at most 8 series"),
        ]:
            said = documents.make_chart.invoke({**good, **change})
            self.assertTrue(said.startswith("Error:") and expect in said, said)
        self.assertEqual(list(self.root.iterdir()), [])


class ReadPdf(InAFolder):
    def test_page_ranges(self):
        for pages, expect in [("", [1, 2, 3, 4, 5]), ("3", [3]), ("2-4", [2, 3, 4]), ("1,4-", [1, 4, 5]), ("-2", [1, 2]), ("4-99", [4, 5])]:
            self.assertEqual(documents._wanted(pages, 5), expect, pages)
        for pages in ["x", "9", "3-2", ","]:
            with self.assertRaises(ValueError, msg=pages):
                documents._wanted(pages, 5)

    def test_reading_stays_in_the_folder_and_reports_errors_as_text(self):
        (self.root / "blank.pdf").write_bytes(blank_pdf(3))
        said = documents.read_pdf.invoke({"path": "/blank.pdf", "pages": "2-"})
        self.assertTrue(said.startswith("/blank.pdf: 3 pages"), said)
        self.assertIn("--- page 2 ---\n(no text on this page", said)
        self.assertNotIn("--- page 1 ---", said)
        (self.root / "notes.txt").write_text("not a pdf")
        for path in ["/missing.pdf", "/../../etc/passwd", "/notes.txt"]:
            self.assertTrue(documents.read_pdf.invoke({"path": path}).startswith("Error:"), path)

    def test_a_long_document_stops_early_and_says_how_to_continue(self):
        reader = mock.Mock(is_encrypted=False)
        reader.pages = [mock.Mock(extract_text=mock.Mock(return_value=f"page {n} " + "word " * 1100)) for n in range(1, 6)]
        (self.root / "long.pdf").write_bytes(b"%PDF-")
        with mock.patch.object(documents, "_open_pdf", return_value=reader):
            said = documents.read_pdf.invoke({"path": "/long.pdf"})
        self.assertIn("--- page 2 ---", said)
        self.assertNotIn("--- page 3 ---", said)
        self.assertIn('read_pdf(path, pages="3-")', said)
        self.assertLess(len(said), documents.READ_CHARS + 500)

    def test_a_pdf_on_the_web_is_read_as_text(self):
        self.assertIn("--- page 2 of 2 ---", documents.pdf_text(blank_pdf(2)))
        self.assertIs(web.pdf_text, documents.pdf_text)


class Math(unittest.TestCase):
    def test_latex_becomes_mathml_and_prices_and_code_are_left_alone(self):
        text = "Solve $x^2=4$ for $5 or $10.\n\n$$\\frac{a}{b}$$\n\n`$y$` and \\(z\\)\n\n```\n$w$\n```\n"
        page = documents._markdown_page(text)
        self.assertEqual(page.count("<math"), 3)  # x^2=4, the fraction, and z.
        self.assertIn('display="block"', page)
        self.assertIn("for $5 or $10.", page)
        self.assertIn("<code>$y$</code>", page)
        self.assertIn("$w$", page)
        self.assertNotIn("charm-math", page)


class WritePdf(InAFolder):
    def test_markdown_with_a_chart_becomes_a_pdf_that_reads_back(self):
        documents.make_chart.invoke({"output": "/fig.png", "kind": "bar", "labels": ["a", "b"], "series": {"S": [1, 2]}})
        (self.root / "pset.md").write_text("# Problem Set 1\n\nAnswer: **42**.\n\n| x | y |\n|---|---|\n| 1 | 2 |\n\n![fig](fig.png)\n")
        said = self.write_pdf(source="/pset.md")
        self.assertRegex(said, r"^Wrote /pset\.pdf: 1 page, \d+ KB\.$")
        text = documents.read_pdf.invoke({"path": "/pset.pdf"})
        self.assertIn("Problem Set 1", text)
        self.assertIn("Answer: 42.", text)
        from pypdf import PdfReader

        self.assertEqual(len(PdfReader(self.root / "pset.pdf").pages[0].images), 1)  # The chart is inside the PDF.

    def test_html_keeps_its_own_layout_and_reports_the_page_count(self):
        (self.root / "cv").mkdir()
        (self.root / "cv/resume.html").write_text(
            "<html><head><style>@page{size:letter;margin:1in} .page{break-after:page}</style></head>"
            "<body><div class='page'><h1>Ada Lovelace</h1></div><p>Second page</p></body></html>"
        )
        said = self.write_pdf(source="/cv/resume.html", output="/out/resume.pdf")
        self.assertIn("Wrote /out/resume.pdf: 2 pages", said)
        self.assertIn("Ada Lovelace", documents.read_pdf.invoke({"path": "/out/resume.pdf", "pages": "1"}))

    def test_nothing_outside_the_folder_is_read_written_or_loaded(self):
        outside = Path(tempfile.mkdtemp()) / "secret.png"
        outside.write_bytes(b"\x89PNG secret")
        (self.root / "a.md").write_text(f"# A\n\n![x]({outside})\n\n![y](../../secret.png)\n\n![z](https://example.com/z.png)\n")
        said = self.write_pdf(source="/a.md")
        self.assertIn("Wrote /a.pdf", said)
        self.assertEqual(said.count("no such file in the files folder"), 2)
        self.assertIn("only pictures in the files folder", said)
        for arguments in [{"source": "/../../etc/hosts"}, {"source": "/a.md", "output": "/../a.pdf"}, {"source": "/a.md", "output": "/a.txt"}, {"source": "/a.pdf"}]:
            self.assertTrue(asyncio.run(documents.write_pdf.ainvoke(arguments)).startswith("Error:"), arguments)


class Wiring(unittest.TestCase):
    def test_the_agent_has_the_document_tools(self):
        with (
            mock.patch.object(service, "create_deep_agent") as create,
            mock.patch.object(service, "build_model", return_value=fake_model()),
            mock.patch.object(service, "gmail_available", return_value=False),
        ):
            service.build_agent([])
        kwargs = create.call_args.kwargs
        names = [getattr(tool, "name", None) for tool in kwargs["tools"]]
        for name in ("read_pdf", "write_pdf", "make_chart"):
            self.assertIn(name, names)
            self.assertNotIn(name, kwargs["interrupt_on"])  # Local files only: nothing to approve.
        self.assertIn("write_pdf", kwargs["system_prompt"])


if __name__ == "__main__":
    unittest.main()
