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
            "Send a Duo text passcode to the user's phone ending 3743 to sign in to NYU Brightspace Send a passcode",
            "Send me an SMS verification code",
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

    def test_a_course_site_stops_only_handing_in(self):
        for url in (
            "https://www.gradescope.com/courses/1/assignments/2",
            "https://bcourses.berkeley.edu/courses/1",
            "https://brightspace.nyu.edu/d2l/home",
            "https://nyu.instructure.com/courses/1",
            "https://canvas.mit.edu/",
        ):
            self.assertIsNotNone(_page.hard_stop("Submit", url), url)
            self.assertIsNotNone(_page.hard_stop("Upload PDF", url), url)
            self.assertIsNone(_page.hard_stop("Delete draft", url), url)
            self.assertIsNone(_page.hard_stop("Accept", url), url)

    def test_a_mail_site_stops_only_sending(self):
        self.assertIsNotNone(_page.hard_stop("Send", "https://mail.google.com/mail/u/0/"))
        self.assertIsNone(_page.hard_stop("Delete", "https://mail.google.com/mail/u/0/"))
        self.assertIsNone(_page.hard_stop("Archive", "https://outlook.office.com/mail/"))
        self.assertTrue(_page.messaging_site("https://www.linkedin.com/messaging/thread/1"))
        self.assertTrue(_page.messaging_site("https://app.slack.com/client/T1"))
        for url in ("https://www.linkedin.com/jobs/", "https://login.microsoftonline.com/common/login", "https://shibboleth.nyu.edu/idp"):
            self.assertFalse(_page.messaging_site(url), url)


class AsksAnyway(unittest.TestCase):
    def test_what_waits_for_the_user(self):
        self.assertIsNotNone(bypass.asks_anyway("request_secret", "{}", "t"))
        self.assertIsNotNone(bypass.asks_anyway("GMAIL_SEND_EMAIL", json.dumps({"to": "a@b.co"}), "t"))
        self.assertIsNotNone(bypass.asks_anyway("send_message", "{}", "t"))
        invite = {"summary": "Sync", "attendees": ["a@b.co"]}
        self.assertIsNotNone(bypass.asks_anyway("GOOGLECALENDAR_CREATE_EVENT", json.dumps(invite), "t"))
        confirm = {"description": "Submit HW 4 on Gradescope", "element": "3", "label": "Submit"}
        self.assertIsNotNone(bypass.asks_anyway("browser_confirm_action", json.dumps(confirm), "t"))
        on_course = {"description": "Press it", "label": "Submit", "url": "https://www.gradescope.com/x"}
        self.assertIsNotNone(bypass.asks_anyway("browser_confirm_action", json.dumps(on_course), "t"))
        on_mail = {"description": "Delete the spam thread", "label": "Delete", "url": "https://mail.google.com/x"}
        self.assertIsNone(bypass.asks_anyway("browser_confirm_action", json.dumps(on_mail), "t"))

    def test_what_answers_itself(self):
        self.assertIsNone(bypass.asks_anyway("GOOGLEDRIVE_TRASH_FILE", "{}", "t"))
        self.assertIsNone(bypass.asks_anyway("delete", "{}", "t"))
        self.assertIsNone(bypass.asks_anyway("GOOGLECALENDAR_CREATE_EVENT", json.dumps({"summary": "Gym"}), "t"))
        with mock.patch.object(bypass, "browser_page_url", return_value="https://shop.example.com/cart"):
            pay = {"description": "Pay $12 for one mug", "element": "4", "label": "Place order"}
            self.assertIsNone(bypass.asks_anyway("browser_confirm_action", json.dumps(pay), "t"))

    def test_coursework_put_in_drive_waits_and_other_files_do_not(self):
        essay = {"file_name": "Assignment5_Joy_List", "text_content": "Joy is a list of small things.", "parent_id": "f1"}
        self.assertIsNotNone(bypass.asks_anyway("GOOGLEDRIVE_CREATE_FILE_FROM_TEXT", json.dumps(essay), "t"))
        draft = {"file_id": "x", "content": "WRM midterm essay draft, second pass"}
        self.assertIsNotNone(bypass.asks_anyway("GOOGLEDRIVE_EDIT_FILE", json.dumps(draft), "t"))
        notes = {"file_name": "Hone outreach shortlist", "text_content": "Five people to write to."}
        self.assertIsNone(bypass.asks_anyway("GOOGLEDRIVE_CREATE_FILE_FROM_TEXT", json.dumps(notes), "t"))

    def test_the_page_judged_is_the_one_in_the_chat_asking(self):
        pages = {"homework": "https://www.gradescope.com/courses/1", "shopping": "https://shop.example.com/cart"}
        with mock.patch.object(bypass, "browser_page_url", side_effect=lambda chat: pages.get(chat, "")):
            submit = json.dumps({"description": "Press it", "element": "4", "label": "Submit"})
            self.assertIsNotNone(bypass.asks_anyway("browser_confirm_action", submit, "homework"))
            self.assertIsNone(bypass.asks_anyway("browser_confirm_action", submit, "shopping"))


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


class VaultSites(unittest.TestCase):
    """A saved password works across its whole site, and on a sign-in service for an account at that site."""

    @staticmethod
    def entry(domain: str, username: str = "") -> dict:
        return {"id": "s", "label": "x", "kind": "password", "domain": domain, "username": username, "created_at": ""}

    def test_one_entry_covers_the_whole_site(self):
        nyu = self.entry("nyu.edu")
        for url in ("https://nyu.edu/", "https://shibboleth.nyu.edu/idp", "https://brightspace.nyu.edu/d2l", "https://sis.portal.nyu.edu/"):
            self.assertTrue(repo.fits_site(nyu, url), url)
        self.assertTrue(repo.fits_site(self.entry("brightspace.nyu.edu"), "https://shibboleth.nyu.edu/"))
        self.assertTrue(repo.fits_site(self.entry("www.bbc.co.uk"), "https://account.bbc.co.uk/"))

    def test_other_sites_never_get_it(self):
        nyu = self.entry("nyu.edu")
        for url in ("https://nyu.edu.evil.com/", "https://notnyu.edu/", "https://evil.com/nyu.edu", "https://login.microsoftonline.com/"):
            self.assertFalse(repo.fits_site(nyu, url), url)
        self.assertFalse(repo.fits_site(self.entry("bbc.co.uk"), "https://evil.co.uk/"))
        # Anyone can own a subdomain of a shared host, so each one is its own site.
        self.assertFalse(repo.fits_site(self.entry("alice.github.io"), "https://mallory.github.io/"))
        self.assertTrue(repo.fits_site(self.entry("alice.github.io"), "https://alice.github.io/login"))

    def test_a_sign_in_service_gets_it_for_an_account_at_the_site(self):
        nyu = self.entry("nyu.edu", "sk1234@nyu.edu")
        self.assertTrue(repo.fits_site(nyu, "https://login.microsoftonline.com/common/oauth2"))
        self.assertTrue(repo.fits_site(nyu, "https://accounts.google.com/signin"))
        self.assertFalse(repo.fits_site(self.entry("nyu.edu", "sk1234"), "https://login.microsoftonline.com/"))
        self.assertFalse(repo.fits_site(self.entry("nyu.edu", "me@gmail.com"), "https://login.microsoftonline.com/"))
        self.assertFalse(repo.fits_site(nyu, "https://microsoftonline.com.evil.io/"))


class AutoApprove(unittest.TestCase):
    """runtime._stream answers a batch of approvals itself in bypass mode, unless one of them still asks."""

    def run_turn(self, pauses: list[dict], on: bool, problems: dict[str, str] | None = None) -> tuple[list[dict], list]:
        inputs: list = []
        problems = problems or {}

        async def problem(name, raw, thread_id):
            return problems.get(json.loads(raw).get("description", name), "")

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
            mock.patch.object(runtime, "approval_problem", problem),
        ):
            return asyncio.run(drain()), inputs

    def test_a_broken_call_is_refused_without_asking_the_user(self):
        events, inputs = self.run_turn([self.PAY], on=False, problems={"Pay $5": "Error: control [86] is gone"})
        self.assertEqual([e.get("text") for e in events], ["working", "done"])
        self.assertEqual(inputs[1].resume["decisions"], [{"type": "reject", "message": "Error: control [86] is gone"}])

    def test_only_the_working_calls_of_a_batch_are_shown_and_the_broken_one_is_put_back(self):
        runtime._held_reasons.clear()
        events, inputs = self.run_turn([self.PAY, self.SEND], on=False, problems={"Pay $5": "Error: bad"})
        self.assertEqual(events[-1], self.SEND)
        self.assertEqual(len(inputs), 1)
        answer = runtime._answer("t", ["approve"])
        self.assertEqual(answer.resume["decisions"], [{"type": "reject", "message": "Error: bad"}, {"type": "approve"}])
        self.assertNotIn("t", runtime._held_reasons)

    PAY = {"type": "approval", "id": "1", "name": "browser_confirm_action", "input": json.dumps({"description": "Pay $5", "label": "Pay"})}
    SEND = {"type": "approval", "id": "2", "name": "GMAIL_SEND_EMAIL", "input": json.dumps({"to": "a@b.co"})}

    def test_bypass_answers_and_the_turn_goes_on(self):
        with mock.patch("charm_agent.service.bypass.browser_page_url", return_value=""):
            events, inputs = self.run_turn([self.PAY], on=True)
        self.assertEqual([e.get("text") for e in events], ["working", "done"])
        self.assertEqual(len(inputs), 2)
        self.assertEqual(inputs[1].resume["decisions"], [{"type": "approve"}])

    def test_the_page_judged_is_the_tab_of_the_chat_running_the_turn(self):
        submit = {**self.PAY, "input": json.dumps({"description": "Press it", "label": "Submit"})}
        pages = {"t": "https://www.gradescope.com/courses/1"}
        with mock.patch("charm_agent.service.bypass.browser_page_url", side_effect=lambda chat: pages.get(chat, "")):
            events, inputs = self.run_turn([submit], on=True)
        self.assertEqual(events[-1], submit)
        self.assertEqual(len(inputs), 1)

    def test_off_the_user_is_asked(self):
        events, inputs = self.run_turn([self.PAY], on=False)
        self.assertEqual(events[-1], self.PAY)
        self.assertEqual(len(inputs), 1)

    def test_one_hard_stop_sends_the_whole_batch_to_the_user(self):
        with mock.patch("charm_agent.service.bypass.browser_page_url", return_value=""):
            events, inputs = self.run_turn([self.PAY, self.SEND], on=True)
        self.assertEqual(events[-2:], [self.PAY, self.SEND])
        self.assertEqual(len(inputs), 1)



class ApprovalProblems(unittest.TestCase):
    """bypass.approval_problem: a call that cannot work is caught before the user is asked."""

    def check(self, name, args):
        return asyncio.run(bypass.approval_problem(name, json.dumps(args), "t"))

    def test_a_secret_of_a_kind_the_vault_does_not_take_is_refused_with_the_kinds(self):
        said = self.check("request_secret", {"label": "Visa", "kind": "card", "domain": "shop.example.com"})
        self.assertIn("password, api_key, other", said)
        self.assertEqual(self.check("request_secret", {"label": "GitHub", "kind": "password", "domain": "github.com"}), "")
        self.assertIn("not a website", self.check("request_secret", {"label": "GitHub", "kind": "password", "domain": "github"}))

    def test_confirm_needs_element_or_url(self):
        with mock.patch("charm_agent.providers.browser._browser", None):
            self.assertIn("not both and not neither", self.check("browser_confirm_action", {"description": "Pay"}))
            self.assertIn("not running", self.check("browser_confirm_action", {"description": "Pay", "element": "3", "label": "Pay"}))
            self.assertEqual(self.check("browser_confirm_action", {"description": "Open", "url": "https://a.example/x"}), "")

    def test_confirm_on_a_stale_control_is_refused(self):
        browser = mock.Mock()
        browser.check_confirm = mock.AsyncMock(return_value="Error: control [86] is not on the page now.")
        with mock.patch("charm_agent.providers.browser._browser", browser):
            said = self.check("browser_confirm_action", {"description": "Sign in", "element": "86", "label": "Next"})
        self.assertIn("not on the page", said)
        browser.check_confirm.assert_awaited_once_with("t", "Sign in", "86", "Next", "")

    def test_other_tools_are_never_judged(self):
        self.assertEqual(self.check("GMAIL_SEND_EMAIL", {}), "")


if __name__ == "__main__":
    unittest.main()
