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
    plain,
    reply_to,
    settings,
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
        self.assertEqual(reply_to(Inbound("+1", "time?", "a"), call, list), "Looking.\n\nIt is noon.")
        self.assertEqual(calls, [("/chat", {"message": "time?", "source": "imessage"})])

    def test_an_approval_texted_is_answered_by_text(self):
        waits: list[dict] = []

        def script(path, body):
            if path == "/chat":
                waits.append({"id": "1", "name": "send_email", "input": "{}", "type": "approval"})
                return [{"type": "approval", "id": "1", "name": "send_email", "input": "{}"}]
            waits.clear()
            return [{"type": "text", "text": "Sent."}]

        call, calls = agent(script)
        self.assertIn("Reply yes or no", reply_to(Inbound("+2", "send it", "a"), call, lambda: waits))
        self.assertEqual(reply_to(Inbound("+2", "hmm", "b"), call, lambda: waits), "An action is waiting. Reply yes or no.")
        self.assertEqual(reply_to(Inbound("+2", "Yes", "c"), call, lambda: waits), "Sent.")
        self.assertEqual(calls[-1], ("/resume", {"decisions": ["approve"], "ids": ["1"]}))

    def test_a_yes_never_answers_a_question_that_was_not_texted(self):
        call, calls = agent(lambda path, body: [{"type": "text", "text": "Done."}])
        # Asked on the web page, never texted: the first reply shows them, and answers nothing.
        waits = [
            {"id": "w1", "name": "send_email", "input": '{"to": "a@b.c"}', "type": "approval"},
            {"id": "w2", "name": "create_event", "input": "{}", "type": "approval"},
        ]
        shown = reply_to(Inbound("+5", "yes", "a"), call, lambda: waits)
        self.assertIn("send_email", shown)
        self.assertIn("create_event", shown)
        self.assertEqual(calls, [])
        reply_to(Inbound("+5", "no", "b"), call, lambda: waits)
        self.assertEqual(calls, [("/resume", {"decisions": ["reject", "reject"], "ids": ["w1", "w2"]})])
        # What waits changed since the last text: shown again before any yes counts.
        waits = [{"id": "w3", "name": "send_email", "input": "{}", "type": "approval"}]
        self.assertIn("Needs your approval", reply_to(Inbound("+5", "yes", "c"), call, lambda: waits))
        self.assertEqual(len(calls), 1)

    def test_a_vault_form_cannot_be_approved_by_text(self):
        call, calls = agent(lambda path, body: [{"type": "text", "text": "Skipped."}])
        form = [{"id": "s1", "name": "request_secret", "input": "{}", "type": "secret_request"}]
        self.assertIn("web page", reply_to(Inbound("+4", "yes", "a"), call, lambda: form))
        self.assertIn("web page", reply_to(Inbound("+4", "yes", "a2"), call, lambda: form))
        self.assertEqual(calls, [])
        self.assertEqual(reply_to(Inbound("+4", "no", "b"), call, lambda: form), "Skipped.")
        self.assertEqual(calls, [("/resume", {"decisions": ["reject"], "ids": ["s1"]})])

    def test_a_no_beside_a_vault_form_says_it_turns_down_everything(self):
        call, calls = agent(lambda path, body: [{"type": "text", "text": "Skipped both."}])
        waits = [
            {"id": "s1", "name": "request_secret", "input": "{}", "type": "secret_request"},
            {"id": "w1", "name": "send_email", "input": "{}", "type": "approval"},
        ]
        reply_to(Inbound("+6", "hi", "a"), call, lambda: waits)
        self.assertIn("turn all 2 down", reply_to(Inbound("+6", "yes", "b"), call, lambda: waits))
        self.assertEqual(calls, [])
        reply_to(Inbound("+6", "no", "c"), call, lambda: waits)
        self.assertEqual(calls, [("/resume", {"decisions": ["reject", "reject"], "ids": ["s1", "w1"]})])

    def test_errors(self):
        call, _ = agent(lambda path, body: [{"type": "error", "message": "boom"}])
        self.assertEqual(reply_to(Inbound("+3", "hi", "b"), call, list), "Error: boom")

    def test_dedupe_and_plain(self):
        self.assertTrue(first_sight("x1"))
        self.assertFalse(first_sight("x1"))
        self.assertEqual(plain("# Title\n[a](https://b.c)"), "Title\na (https://b.c)")


if __name__ == "__main__":
    unittest.main()
