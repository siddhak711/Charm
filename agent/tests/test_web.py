"""Offline tests for reading a web page by address. The only server is one on this machine.

Run: python3 -m unittest discover -s tests -t .
"""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    from charm_agent import service
    from tests.fakes import fake_model
    from charm_agent.providers import _net, web
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error

ARTICLE = """<!doctype html><html><head><title>Syllabus  for CS 101</title><style>p{color:red}</style>
<script>var secret = "do not show";</script></head><body>
<header><nav><a href="/">Home</a> <a href="/courses">Courses</a></nav></header>
<main><h1>CS 101</h1><p>Lectures are on <b>Monday</b> and
   Wednesday.</p>
<h2>Grading</h2><ul><li>Homework: 40%</li><li>Final: <a href="exam.html#room">details</a></li></ul>
<table><tr><th>Week</th><th>Topic</th></tr><tr><td>1</td><td>Loops</td></tr></table>
<p>Unclosed paragraph<p>Next one &amp; more <a href="javascript:void(0)">ignored</a></p>
<pre>for i in range(3):
    print(i)</pre>
<button>Sign up</button></main>
<footer>Copyright <a href="/legal">Legal</a></footer></body></html>"""


class Readable(unittest.TestCase):
    def test_main_content_with_links_and_no_menus_or_scripts(self):
        title, text = web.readable(ARTICLE, "https://uni.test/cs101/index.html")
        self.assertEqual(title, "Syllabus for CS 101")
        self.assertEqual(
            text.splitlines(),
            [
                "# CS 101",
                "Lectures are on Monday and Wednesday.",
                "## Grading",
                "- Homework: 40%",
                "- Final: [details](https://uni.test/cs101/exam.html)",
                "Week | Topic",
                "1 | Loops",
                "Unclosed paragraph",
                "Next one & more ignored",
                "for i in range(3):",
                "    print(i)",
            ],
        )

    def test_a_page_with_no_main_keeps_its_body_but_not_its_menus(self):
        html = "<nav><a href='/a'>Menu</a></nav><div><p>" + "Body text. " * 30 + "</p></div><footer>Foot</footer>"
        _, text = web.readable(html, "https://x.test/")
        self.assertIn("Body text.", text)
        self.assertNotIn("Menu", text)
        self.assertNotIn("Foot", text)

    def test_menus_named_by_class_or_role_and_hidden_parts_are_dropped(self):
        html = (
            "<main><div class='site-dropdown lang'><ul><li><a href='/fr'>Français</a></li></ul></div>"
            "<div role='navigation'>Jump to</div><p hidden>Not shown</p><p style='display: none'>Nor this</p>"
            "<p>" + "Kept text. " * 30 + "</p></main>"
        )
        text = web.readable(html, "https://x.test/")[1]
        self.assertTrue(text.startswith("Kept text."), text[:80])
        for gone in ["Français", "Jump to", "Not shown", "Nor this"]:
            self.assertNotIn(gone, text)

    def test_a_sliver_marked_main_does_not_hide_the_page(self):
        html = "<main><p>Hi</p></main><div><p>" + "The real content. " * 40 + "</p></div>"
        self.assertIn("The real content.", web.readable(html, "https://x.test/")[1])


class _Site(BaseHTTPRequestHandler):
    seen: list[str] = []

    def do_GET(self):
        _Site.seen.append(self.path)
        if self.path == "/to-private":
            self.send_response(302)
            self.send_header("location", f"http://localhost:{self.server.server_port}/secret")
            self.end_headers()
            return
        if self.path == "/moved":
            self.send_response(301)
            self.send_header("location", "/article")
            self.end_headers()
            return
        kind, body = {
            "/article": ("text/html; charset=utf-8", ARTICLE.encode()),
            "/long": ("text/html", ("<main>" + "".join(f"<p>Paragraph {n} of the long page.</p>" for n in range(600)) + "</main>").encode()),
            "/notes.txt": ("text/plain; charset=latin-1", "caf\xe9 notes".encode("latin-1")),
            "/photo": ("image/png", b"\x89PNG\x00\x00"),
            "/secret": ("text/plain", b"SECRET"),
        }.get(self.path, (None, b""))
        self.send_response(200 if kind else 404)
        self.send_header("content-type", kind or "text/plain")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Fetch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _Site.seen.clear()
        web._pages.clear()
        allowed = f"127.0.0.1:{self.server.server_port}"
        real = _net.refuse_url
        for patch in [
            # Let this one test site through the address guard, and take the direct (no proxy) path.
            mock.patch.object(web, "refuse_url", lambda url, resolve=True: None if allowed in url else real(url, resolve)),
            mock.patch.object(web, "public_ip", lambda address: address == "127.0.0.1" or _net.public_ip(address)),
            mock.patch.object(web, "proxied", lambda scheme="https": False),
        ]:
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_page_comes_back_as_text_under_its_final_address(self):
        said = web.read_page(self.base + "/moved")
        self.assertTrue(said.startswith(f"{self.base}/article\n\n# CS 101\nLectures are on"), said[:200])
        self.assertIn(f"[details]({self.base}/exam.html)", said)
        self.assertNotIn("do not show", said)
        self.assertEqual(web.fetch_url.invoke({"url": self.base + "/notes.txt"}), f"{self.base}/notes.txt\n\ncafé notes")

    def test_long_pages_are_capped_and_continue_without_a_second_fetch(self):
        first = web.read_page(self.base + "/long")
        self.assertLess(len(first), web.FETCH_CHARS + 300)
        offset = int(first.rsplit("offset=", 1)[1].split(")")[0])
        rest = web.read_page(self.base + "/long", offset)
        self.assertNotIn("Paragraph 0 of", rest)
        self.assertEqual(_Site.seen, ["/long"])
        self.assertIn("Nothing past offset", web.read_page(self.base + "/long", 10**7))

    def test_failures_come_back_as_text(self):
        self.assertIn("answered 404", web.read_page(self.base + "/missing"))
        self.assertIn("not text", web.read_page(self.base + "/photo"))
        for url in ["file:///etc/passwd", "ftp://example.com/x", "http://localhost:1/", "http://10.0.0.1/", "http://169.254.169.254/"]:
            self.assertTrue(web.read_page(url).startswith("Error"), url)

    def test_a_link_that_acts_when_opened_is_not_read(self):
        for path in ["/invite/9/accept", "/unsubscribe"]:
            said = web.read_page(self.base + path)
            self.assertTrue(said.startswith("Error") and "browser_confirm_action" in said, said)
        self.assertEqual(_Site.seen, [])

    def test_a_redirect_to_this_machine_is_not_followed(self):
        said = web.read_page(self.base + "/to-private")
        self.assertTrue(said.startswith("Error"), said)
        self.assertNotIn("SECRET", said)
        self.assertEqual(_Site.seen, ["/to-private"])

    def test_the_connection_goes_to_the_address_that_was_checked(self):
        # A name that passes the check and then resolves to this network: every address is refused at connect.
        with mock.patch.object(web.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("192.168.1.9", 80))]):
            with self.assertRaises(OSError):
                web._connect_checked("rebind.test", 80, 1)


class Wiring(unittest.TestCase):
    def test_the_agent_has_the_page_reader_and_is_told_to_prefer_it(self):
        with (
            mock.patch.object(service, "create_deep_agent") as create,
            mock.patch.object(service, "build_model", return_value=fake_model()),
            mock.patch.object(service, "gmail_available", return_value=False),
        ):
            service.build_agent([])
        kwargs = create.call_args.kwargs
        self.assertIn("fetch_url", [getattr(tool, "name", None) for tool in kwargs["tools"]])
        self.assertIn("fetch_url", kwargs["system_prompt"])
        self.assertNotIn("fetch_url", kwargs["interrupt_on"])


if __name__ == "__main__":
    unittest.main()
