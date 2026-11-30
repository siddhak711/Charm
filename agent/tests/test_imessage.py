"""Tests for the iMessage bridge. Standard library only. The agent and Sendblue are replaced by fakes."""

import json
import os
import unittest

os.environ.update(  # Before the import: config reads it once.
    SENDBLUE_API_KEY_ID="id",
    SENDBLUE_API_SECRET_KEY="key",
    SENDBLUE_FROM_NUMBER="+1 (555) 000-1111",
    CHARM_IMESSAGE_WEBHOOK_SECRET="s3cret",
    CHARM_IMESSAGE_ALLOWED="+1 555 222 3333",
)

from charm_imessage.runtime import (  # noqa: E402
    Inbound,
    first_sight,
    missing_settings,
    parse_inbound,
    pending,
    plain,
    reply_to,
    settings,
    thread_id,
)

ME = "+15552223333"


def agent(script):
    calls = []

    def call(path, body):
        calls.append((path, body))
        return iter(script(path, body))

    return call, calls


def hook(**fields):
    return json.dumps({"content": "hi", "from_number": ME, "is_outbound": False, "message_handle": "m1", **fields}).encode()


class Bridge(unittest.TestCase):
    def test_settings(self):
        self.assertEqual(missing_settings(), [])
        self.assertEqual(settings.from_number, "+15550001111")
        self.assertEqual(settings.allowed_numbers, frozenset({ME}))

    def test_webhook_secret(self):
        with self.assertRaises(PermissionError):
            parse_inbound({}, "", hook())
        with self.assertRaises(PermissionError):
            parse_inbound({"x": "wrong"}, "secret=wrong", hook())
        self.assertEqual(parse_inbound({}, "secret=s3cret", hook()), Inbound(ME, "hi", "m1"))
        self.assertEqual(parse_inbound({"sb-signing-secret": "s3cret"}, "", hook()), Inbound(ME, "hi", "m1"))

    def test_webhook_filters(self):
        self.assertIsNone(parse_inbound({}, "secret=s3cret", hook(is_outbound=True)))
        self.assertIsNone(parse_inbound({}, "secret=s3cret", hook(group_id="g")))
        self.assertIsNone(parse_inbound({}, "secret=s3cret", hook(content="")))
        with self.assertRaises(ValueError):
            parse_inbound({}, "secret=s3cret", b"nope")

    def test_reply_joins_text_and_hides_tools(self):
        call, calls = agent(
            lambda path, body: [
                {"type": "text", "text": "Looking. "},
                {"type": "tool", "id": "1", "name": "current_time", "input": "{}"},
                {"type": "tool_result", "id": "1", "output": "now"},
                {"type": "text", "text": "It is **noon**."},
            ]
        )
        self.assertEqual(reply_to(Inbound("+1", "time?", "a"), call), "Looking.\n\nIt is noon.")
        self.assertEqual(calls, [("/chat", {"thread_id": thread_id("+1"), "message": "time?"})])

    def test_approval_round_trip(self):
        def script(path, body):
            if path == "/chat":
                return [{"type": "approval", "id": "1", "name": "send_email", "input": "{}"}]
            return [{"type": "text", "text": "Sent."}]

        call, calls = agent(script)
        thread = thread_id("+2")
        self.assertIn("Reply yes or no", reply_to(Inbound("+2", "send it", "a"), call))
        self.assertEqual(pending(thread), 1)
        self.assertEqual(reply_to(Inbound("+2", "hmm", "b"), call), "An action is waiting. Reply yes or no.")
        self.assertEqual(reply_to(Inbound("+2", "Yes", "c"), call), "Sent.")
        self.assertEqual(calls[-1], ("/resume", {"thread_id": thread, "decisions": ["approve"]}))
        self.assertEqual(pending(thread), 0)

    def test_new_thread_and_errors(self):
        call, _ = agent(lambda path, body: [{"type": "error", "message": "boom"}])
        before = thread_id("+3")
        self.assertEqual(reply_to(Inbound("+3", "/new", "a"), call), "New conversation started.")
        self.assertNotEqual(thread_id("+3"), before)
        self.assertEqual(reply_to(Inbound("+3", "hi", "b"), call), "Error: boom")

    def test_dedupe_and_plain(self):
        self.assertTrue(first_sight("x1"))
        self.assertFalse(first_sight("x1"))
        self.assertEqual(plain("# Title\n[a](https://b.c)"), "Title\na (https://b.c)")


if __name__ == "__main__":
    unittest.main()
