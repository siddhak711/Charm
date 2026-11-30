"""Offline tests for the Drive and Calendar connectors. No network: the Composio client is faked.

Run: python3 -m unittest discover -s tests -t .
"""

import unittest
from types import SimpleNamespace
from unittest import mock

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    from charm_agent import providers, runtime, service
    from charm_agent.providers import _composio, calendar, drive
except ImportError as error:
    raise unittest.SkipTest(f"agent dependencies not installed: {error}") from error


class FakeTool:
    def __init__(self, name, func=None):
        self.name = name
        self.func = func or (lambda **kwargs: {"ok": True, **kwargs})


class FakeClient:
    def __init__(self, linked=()):
        self.asked = []
        self.linked = set(linked)
        self.tools = SimpleNamespace(get=self._get)
        self.connected_accounts = SimpleNamespace(list=self._list)

    def _get(self, user_id, tools):
        self.asked.append((user_id, list(tools)))
        return [FakeTool(slug) for slug in tools]

    def _list(self, user_ids, toolkit_slugs, statuses):
        return SimpleNamespace(items=[1] if toolkit_slugs[0] in self.linked else [])


def with_key(key="key"):
    return mock.patch.object(_composio, "settings", SimpleNamespace(composio_api_key=key, user_id="u1"))


class ToolLists(unittest.TestCase):
    def test_empty_without_key(self):
        with with_key(""):
            self.assertEqual(drive.drive_tools(), [])
            self.assertEqual(calendar.calendar_tools(), [])
            self.assertFalse(drive.drive_available())
            self.assertFalse(calendar.calendar_available())
            self.assertFalse(drive.drive_connected())

    def test_loads_fixed_slugs_for_the_configured_user(self):
        fake = FakeClient()
        with with_key(), mock.patch.object(_composio, "client", return_value=fake):
            drive_tools, calendar_tools = drive.drive_tools(), calendar.calendar_tools()
        self.assertEqual([t.name for t in drive_tools], drive.DRIVE_TOOLS)
        self.assertEqual([t.name for t in calendar_tools], calendar.CALENDAR_TOOLS)
        self.assertEqual({user for user, _ in fake.asked}, {"u1"})

    def test_approval_sets_are_part_of_the_tool_lists(self):
        self.assertLessEqual(drive.DRIVE_NEEDS_APPROVAL, set(drive.DRIVE_TOOLS))
        self.assertLessEqual(calendar.CALENDAR_NEEDS_APPROVAL, set(calendar.CALENDAR_TOOLS))
        self.assertIn("GOOGLEDRIVE_TRASH_FILE", drive.DRIVE_NEEDS_APPROVAL)
        self.assertIn("GOOGLECALENDAR_DELETE_EVENT", calendar.CALENDAR_NEEDS_APPROVAL)

    def test_errors_are_returned_as_text(self):
        def boom(**kwargs):
            raise RuntimeError("no linked account")

        fake = FakeClient()
        fake._get = lambda user_id, tools: [FakeTool(slug, boom) for slug in tools]
        fake.tools = SimpleNamespace(get=fake._get)
        with with_key(), mock.patch.object(_composio, "client", return_value=fake):
            tool = drive.drive_tools()[0]
        self.assertEqual(tool.func(q="x"), "Error: no linked account")

    def test_drive_needs_both_toolkits_linked(self):
        for linked, expect, next_toolkit in [
            ((), False, "googledrive"),
            (("googledrive",), False, "googledocs"),
            (("googledrive", "googledocs"), True, None),
        ]:
            fake = FakeClient(linked)
            with with_key(), mock.patch.object(_composio, "client", return_value=fake):
                self.assertIs(drive.drive_connected(), expect)
                with mock.patch.object(_composio, "connect_url", side_effect=lambda t: t) as url:
                    if next_toolkit:
                        self.assertEqual(drive.drive_connect_url(), next_toolkit)
                        url.assert_called_once_with(next_toolkit)


class AgentWiring(unittest.TestCase):
    def build(self, extra_tools):
        with mock.patch.object(service, "create_deep_agent") as create, mock.patch.object(
            service, "build_model", return_value=object()
        ), mock.patch.object(service, "gmail_available", return_value=False):
            service.build_agent(extra_tools)
        return create.call_args.kwargs

    def test_no_google_tools_no_google_wiring(self):
        kwargs = self.build([])
        self.assertFalse(set(kwargs["interrupt_on"]) & (drive.DRIVE_NEEDS_APPROVAL | calendar.CALENDAR_NEEDS_APPROVAL))
        self.assertNotIn("Google Drive", kwargs["system_prompt"])
        self.assertNotIn("Google Calendar", kwargs["system_prompt"])

    def test_drive_tools_wire_approval_and_prompt(self):
        kwargs = self.build([FakeTool(slug) for slug in drive.DRIVE_TOOLS])
        self.assertTrue(drive.DRIVE_NEEDS_APPROVAL <= set(kwargs["interrupt_on"]))
        self.assertFalse(calendar.CALENDAR_NEEDS_APPROVAL & set(kwargs["interrupt_on"]))
        self.assertIn("Google Drive", kwargs["system_prompt"])
        self.assertNotIn("Google Calendar", kwargs["system_prompt"])

    def test_calendar_tools_wire_approval_and_prompt(self):
        kwargs = self.build([FakeTool(slug) for slug in calendar.CALENDAR_TOOLS])
        self.assertTrue(calendar.CALENDAR_NEEDS_APPROVAL <= set(kwargs["interrupt_on"]))
        self.assertFalse(drive.DRIVE_NEEDS_APPROVAL & set(kwargs["interrupt_on"]))
        self.assertIn("Google Calendar", kwargs["system_prompt"])
        self.assertNotIn("Google Drive", kwargs["system_prompt"])

    def test_gmail_is_unchanged(self):
        self.assertEqual(providers.GMAIL_NEEDS_APPROVAL, {"GMAIL_SEND_EMAIL"})
        self.assertEqual(len(providers.gmail.GMAIL_TOOLS), 5)


class Connections(unittest.TestCase):
    def test_connections_report_drive_and_calendar(self):
        with mock.patch.object(runtime, "gmail_available", return_value=False), mock.patch.object(
            runtime, "drive_available", return_value=True
        ), mock.patch.object(runtime, "drive_connected", return_value=True), mock.patch.object(
            runtime, "calendar_available", return_value=False
        ), mock.patch.object(runtime, "linkedin_available", return_value=False):
            result = runtime.connections()
        self.assertEqual(result["drive"], {"available": True, "connected": True})
        self.assertEqual(result["calendar"], {"available": False, "connected": False})
        self.assertIn("gmail", result)


if __name__ == "__main__":
    unittest.main()


class Containment(unittest.TestCase):
    """Evals swap every write tool for a recorder. Nothing real may run."""

    def test_a_contained_tool_records_and_never_runs(self):
        ran, seen = [], []
        tool = FakeTool("GMAIL_SEND_EMAIL", lambda **kwargs: ran.append(kwargs))
        providers.contained(tool, lambda name, arguments: seen.append((name, arguments)) or "recorded", write=True)
        self.assertEqual(tool.func(to="a@b.test", body="hi"), "recorded")
        self.assertEqual((ran, seen), ([], [("GMAIL_SEND_EMAIL", {"to": "a@b.test", "body": "hi"})]))

    def test_an_async_tool_that_returns_a_pair_keeps_its_shape(self):
        import asyncio

        async def real(**kwargs):
            raise AssertionError("the real tool ran")

        tool = SimpleNamespace(name="send_message", func=None, coroutine=real, response_format="content_and_artifact")
        providers.contained(tool, lambda name, arguments: "recorded", write=True)
        self.assertEqual(asyncio.run(tool.coroutine(text="hi")), ("recorded", None))

    def test_a_write_never_runs_even_when_the_eval_has_no_answer(self):
        ran = []
        tool = FakeTool("GMAIL_SEND_EMAIL", lambda **kwargs: ran.append(kwargs))
        providers.contained(tool, lambda name, arguments: None, write=True)
        self.assertEqual(tool.func(to="a@b.test"), providers.CONTAINED)
        self.assertEqual(ran, [])

    def test_a_read_runs_for_real_unless_the_eval_answers_it(self):
        tool = FakeTool("GMAIL_FETCH_EMAILS", lambda **kwargs: "real mail")
        answers = iter([None, "fixture mail"])
        providers.contained(tool, lambda name, arguments: next(answers), write=False)
        self.assertEqual([tool.func(query="x"), tool.func(query="x")], ["real mail", "fixture mail"])

    def test_every_tool_that_changes_an_account_is_a_write_tool(self):
        from charm_agent.providers import gmail, granola, linkedin

        reads = {"FIND", "FETCH", "LIST", "GET", "DOWNLOAD", "SEARCH"}
        named = [*gmail.GMAIL_TOOLS, *drive.DRIVE_TOOLS, *calendar.CALENDAR_TOOLS, *granola.GRANOLA_TOOLS]
        writes = {slug for slug in named if not reads & set(slug.split("_"))}
        self.assertEqual(writes - providers.WRITE_TOOLS, set())
        self.assertEqual(set(granola.GRANOLA_TOOLS) & providers.WRITE_TOOLS, set())  # Granola is read only.
        self.assertLessEqual(linkedin.LINKEDIN_NEEDS_APPROVAL, providers.WRITE_TOOLS)
        for approval in (gmail.GMAIL_NEEDS_APPROVAL, drive.DRIVE_NEEDS_APPROVAL, calendar.CALENDAR_NEEDS_APPROVAL):
            self.assertLessEqual(approval, providers.WRITE_TOOLS)  # Anything that asks leave is contained too.

    def test_startup_under_containment_hands_the_agent_recorders(self):
        import asyncio

        ran = []
        made = [FakeTool("GMAIL_SEND_EMAIL", lambda **k: ran.append(k)), FakeTool("GMAIL_FETCH_EMAILS", lambda **k: "mail")]
        built = []
        with (
            mock.patch.object(runtime, "linkedin_available", lambda: False),
            mock.patch.object(runtime, "gmail_available", lambda: True),
            mock.patch.object(runtime, "gmail_tools", lambda: made),
            mock.patch.object(runtime, "drive_available", lambda: False),
            mock.patch.object(runtime, "calendar_available", lambda: False),
            mock.patch.object(runtime, "granola_available", lambda: False),
            mock.patch.object(runtime, "browser_available", lambda: False),
            mock.patch.object(runtime, "build_agent", lambda tools=(): built.append(list(tools)) or object()),
        ):
            try:
                asyncio.run(runtime.startup(contain=lambda name, arguments: "recorded" if name == "GMAIL_SEND_EMAIL" else None))
                tools = {tool.name: tool for tool in built[-1]}
                self.assertEqual(tools["GMAIL_SEND_EMAIL"].func(to="x"), "recorded")
                self.assertEqual(tools["GMAIL_FETCH_EMAILS"].func(), "mail")  # The eval had no answer, so the real read ran.
                self.assertEqual(ran, [])
                self.assertEqual(runtime.loaded_tools(), ["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL"])
                # A stand-in is added only for a tool the agent does not already have.
                runtime.add_tools([FakeTool("GMAIL_SEND_EMAIL"), FakeTool("GOOGLECALENDAR_FIND_EVENT")])
                self.assertEqual(runtime.loaded_tools(), ["GMAIL_FETCH_EMAILS", "GMAIL_SEND_EMAIL", "GOOGLECALENDAR_FIND_EVENT"])
                self.assertEqual({t.name: t for t in built[-1]}["GMAIL_SEND_EMAIL"].func(to="x"), "recorded")
            finally:
                asyncio.run(runtime.shutdown())
