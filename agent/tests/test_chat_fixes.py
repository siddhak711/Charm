"""Fixes for failures seen in real chats: a failed turn still replies, a repeated failing call is pointed out,
search engine pages are not scraped, and only fresh sign-in codes are read from Messages."""

import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    import httpx
    from langchain_core.messages import AIMessage, ToolMessage

    from charm_agent import runtime
    from charm_agent.providers import repeats, web
    from charm_agent.service import messages
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


class FailedTurn(unittest.TestCase):
    def test_a_timeout_gets_a_reply_naming_what_was_done(self):
        said = runtime.failure_reply(httpx.ReadTimeout(""), ["browser_open", "browser_read", "browser_read"])
        self.assertIn("took too long", said)
        self.assertIn("browser_open, browser_read x2", said)

    def test_a_failure_before_any_tool_says_nothing_was_done(self):
        self.assertIn("Nothing was done yet", runtime.failure_reply(ValueError("x"), []))

    def test_the_stream_yields_the_reply_before_the_error(self):
        class Broken:
            async def astream(self, *a, **k):
                raise httpx.ReadTimeout("")
                yield  # pragma: no cover

        async def drain():
            return [e async for e in runtime._stream_once("hi", "t", [])]

        old, runtime._agent = runtime._agent, Broken()
        try:
            events = asyncio.run(drain())
        finally:
            runtime._agent = old
        self.assertEqual([e["type"] for e in events], ["text", "error"])
        self.assertIn("took too long", events[0]["text"])


class Repeats(unittest.TestCase):
    def request(self, history):
        return SimpleNamespace(tool_call={"name": "web_search", "args": {"query": "q"}, "id": "new"}, state={"messages": history})

    def test_a_repeat_of_a_failed_call_is_pointed_out(self):
        history = [
            AIMessage("", tool_calls=[{"name": "web_search", "args": {"query": "q"}, "id": "old"}]),
            ToolMessage("Error: 404", tool_call_id="old"),
        ]
        result = repeats._mark(self.request(history), ToolMessage("Error: 404", tool_call_id="new"))
        self.assertIn("already made this exact call", result.content)

    def test_different_arguments_or_a_success_are_left_alone(self):
        history = [
            AIMessage("", tool_calls=[{"name": "web_search", "args": {"query": "other"}, "id": "old"}]),
            ToolMessage("Error: 404", tool_call_id="old"),
        ]
        self.assertEqual(repeats._mark(self.request(history), ToolMessage("Error: 404", tool_call_id="new")).content, "Error: 404")
        history[1] = ToolMessage("results", tool_call_id="old")
        history[0] = AIMessage("", tool_calls=[{"name": "web_search", "args": {"query": "q"}, "id": "old"}])
        self.assertEqual(repeats._mark(self.request(history), ToolMessage("Error: 404", tool_call_id="new")).content, "Error: 404")


class SearchPages(unittest.TestCase):
    def test_search_engine_result_pages_are_refused(self):
        for url in (
            "https://duckduckgo.com/html/?q=hone",
            "https://www.google.com/search?q=hone",
            "bing.com/search?q=x",
            "https://html.duckduckgo.com/html/?q=x",
        ):
            self.assertTrue(web.search_engine_page(url), url)
            self.assertIn("block automated reads", web.read_page(url))
        for url in ("https://www.google.com/maps", "https://duckduckgo.com/about", "https://example.com/search?q=x"):
            self.assertFalse(web.search_engine_page(url), url)


class Codes(unittest.TestCase):
    now = datetime(2026, 12, 6, 17, 0, tzinfo=timezone.utc)

    def rows(self, *items):
        return iter([(1, self.now - timedelta(minutes=age), sender, text) for age, sender, text in items])

    def test_only_recent_codes_are_listed_with_their_time(self):
        found = messages.sign_in_codes(
            self.rows(
                (1, "386767", "NYU will NEVER ask you for this MFA passcode (will expire in 3 minutes): 9988776"),
                (2, "Mom", "call me at 5 about 2026 plans"),
                (180, "386767", "NYU will NEVER ask you for this MFA passcode: 1525362"),
            ),
            self.now,
            5,
        )
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("9988776 from 386767 at "))
        self.assertIn("(1 min ago)", found[0])

    def test_no_fresh_code_means_none(self):
        self.assertEqual(messages.sign_in_codes(self.rows((60, "386767", "Your code is 123456")), self.now, 5), [])


if __name__ == "__main__":
    unittest.main()
