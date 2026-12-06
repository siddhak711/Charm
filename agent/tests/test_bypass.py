"""Bypass mode: what still asks, the saved switch, and approvals that answer themselves.

Needs the agent's own packages, so it is skipped on a bare Python install. Run with:
uv run --directory agent python -m unittest tests.test_bypass
"""

import asyncio
import dataclasses
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from charm_agent import repo, runtime
    from charm_agent.providers import _page
    from charm_agent.service import bypass
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


class HardStops(unittest.TestCase):
    def test_sending_and_coursework_stop(self):
        for text in (
            "Send",
            "Send the email to Maria about Friday",
            "Reply to Jordan's message",
            "Forward this email to Sam",
            "Text to Mom: running late",
            "Submit homework 3 on the course site",
            "Turn in the problem set",
            "Upload my essay draft as the final submission",
        ):
            self.assertIsNotNone(_page.hard_stop(text), text)

    def test_everything_else_goes_ahead(self):
        for text in (
            "Place order",
            "Pay $42.10 for the blue mug",
            "Submit application for Barista",
            "Delete the old draft file",
            "Send me a push",
            "Resend code",
            "Send verification code",
            "Sign in",
            "Accept the meeting invite",
        ):
            self.assertIsNone(_page.hard_stop(text), text)

    def test_mail_messaging_and_course_sites_stop(self):
        for url in (
            "https://mail.google.com/mail/u/0/",
            "https://outlook.office.com/mail/",
            "https://www.linkedin.com/messaging/thread/1",
            "https://www.gradescope.com/courses/1/assignments/2",
            "https://bcourses.berkeley.edu/courses/1",
            "https://brightspace.nyu.edu/d2l/home",
            "https://nyu.instructure.com/courses/1",
            "https://canvas.mit.edu/",
        ):
            self.assertIsNotNone(_page.hard_stop_site(url), url)
        for url in (
            "https://login.microsoftonline.com/common/login",
            "https://api-123.duosecurity.com/frame/prompt",
            "https://shibboleth.nyu.edu/idp/profile/SAML2/POST/SSO",
            "https://www.amazon.com/checkout",
            "https://www.linkedin.com/jobs/",
        ):
            self.assertIsNone(_page.hard_stop_site(url), url)


class AsksAnyway(unittest.TestCase):
    def test_what_waits_for_the_user(self):
        self.assertIsNotNone(bypass.asks_anyway("request_secret", "{}"))
        self.assertIsNotNone(bypass.asks_anyway("GMAIL_SEND_EMAIL", json.dumps({"to": "a@b.co"})))
        self.assertIsNotNone(bypass.asks_anyway("send_message", "{}"))
        invite = {"summary": "Sync", "attendees": ["a@b.co"]}
        self.assertIsNotNone(bypass.asks_anyway("GOOGLECALENDAR_CREATE_EVENT", json.dumps(invite)))
        confirm = {"description": "Submit HW 4 on Gradescope", "element": "3", "label": "Submit"}
        self.assertIsNotNone(bypass.asks_anyway("browser_confirm_action", json.dumps(confirm)))
        on_mail = {"description": "Press it", "url": "https://mail.google.com/x"}
        self.assertIsNotNone(bypass.asks_anyway("browser_confirm_action", json.dumps(on_mail)))

    def test_what_answers_itself(self):
        self.assertIsNone(bypass.asks_anyway("GOOGLEDRIVE_TRASH_FILE", "{}"))
        self.assertIsNone(bypass.asks_anyway("delete", "{}"))
        self.assertIsNone(bypass.asks_anyway("GOOGLECALENDAR_CREATE_EVENT", json.dumps({"summary": "Gym"})))
        with mock.patch.object(bypass, "browser_page_url", return_value="https://shop.example.com/cart"):
            pay = {"description": "Pay $12 for one mug", "element": "4", "label": "Place order"}
            self.assertIsNone(bypass.asks_anyway("browser_confirm_action", json.dumps(pay)))


class SavedSwitch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        from charm_agent.repo import preferences

        self.path = Path(self.tmp.name) / "nested" / "preferences.json"
        patch = mock.patch.object(preferences, "settings", dataclasses.replace(preferences.settings, preferences_file=self.path))
        patch.start()
        self.addCleanup(patch.stop)

    def test_off_by_default_and_saved_owner_only(self):
        self.assertFalse(repo.read_preferences().bypass)
        repo.write_preferences(repo.Preferences(bypass=True))
        self.assertTrue(repo.read_preferences().bypass)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        repo.write_preferences(repo.Preferences(bypass=False))
        self.assertFalse(repo.read_preferences().bypass)

    def test_a_broken_file_means_off(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json")
        with self.assertLogs("uvicorn.error", level="WARNING"):
            self.assertFalse(repo.read_preferences().bypass)


class AutoApprove(unittest.TestCase):
    """runtime._stream answers a batch of approvals itself in bypass mode, unless one of them still asks."""

    def run_turn(self, pauses: list[dict], on: bool) -> tuple[list[dict], list]:
        inputs: list = []

        async def once(graph_input, thread_id, out):
            inputs.append(graph_input)
            if len(inputs) == 1:
                yield {"type": "text", "text": "working"}
                out.extend(pauses)
            else:
                yield {"type": "text", "text": "done"}

        async def drain():
            return [e async for e in runtime._stream("first", "t")]

        prefs = repo.Preferences(bypass=on)
        with (
            mock.patch.object(runtime, "_stream_once", once),
            mock.patch.object(runtime, "read_preferences", lambda: prefs),
            mock.patch.object(runtime, "_trace", lambda *a: True),
        ):
            return asyncio.run(drain()), inputs

    PAY = {"type": "approval", "id": "1", "name": "browser_confirm_action", "input": json.dumps({"description": "Pay $5", "label": "Pay"})}
    SEND = {"type": "approval", "id": "2", "name": "GMAIL_SEND_EMAIL", "input": json.dumps({"to": "a@b.co"})}

    def test_bypass_answers_and_the_turn_goes_on(self):
        with mock.patch("charm_agent.service.bypass.browser_page_url", return_value=""):
            events, inputs = self.run_turn([self.PAY], on=True)
        self.assertEqual([e.get("text") for e in events], ["working", "done"])
        self.assertEqual(len(inputs), 2)
        self.assertEqual(inputs[1].resume["decisions"], [{"type": "approve"}])

    def test_off_the_user_is_asked(self):
        events, inputs = self.run_turn([self.PAY], on=False)
        self.assertEqual(events[-1], self.PAY)
        self.assertEqual(len(inputs), 1)

    def test_one_hard_stop_sends_the_whole_batch_to_the_user(self):
        with mock.patch("charm_agent.service.bypass.browser_page_url", return_value=""):
            events, inputs = self.run_turn([self.PAY, self.SEND], on=True)
        self.assertEqual(events[-2:], [self.PAY, self.SEND])
        self.assertEqual(len(inputs), 1)


if __name__ == "__main__":
    unittest.main()
