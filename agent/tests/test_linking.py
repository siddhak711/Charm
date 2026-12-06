"""Offline tests: each new user message carries the accounts not linked yet, once.

Run: python3 -m unittest discover -s tests -t .
"""

import unittest
from unittest import mock

try:  # The agent's own dependencies live in agent/.venv. Plain python3 skips this file.
    from langchain_core.messages import AIMessage, HumanMessage

    from charm_agent.providers import linking
    from charm_agent.service.tools import ask_to_connect
except ImportError:  # pragma: no cover
    linking = None


@unittest.skipIf(linking is None, "needs the agent's virtualenv")
class NoteUnlinkedTest(unittest.TestCase):
    def setUp(self):
        linking._cache = (0.0, [])

    def run_on(self, messages, linked):
        with mock.patch.object(linking._composio, "available", return_value=True), mock.patch.object(
            linking._composio, "connected", side_effect=lambda toolkit: linked.get(toolkit, False)
        ):
            return linking.NoteUnlinked().before_agent({"messages": messages}, None)

    def test_names_only_unlinked_accounts(self):
        linked = {"gmail": True, "googledrive": True, "googledocs": False, "googlecalendar": True, "granola_mcp": True}
        out = self.run_on([HumanMessage("find my essay", id="m1")], linked)
        text = out["messages"][0].content
        self.assertTrue(text.startswith("find my essay"))
        self.assertTrue(text.endswith("[Accounts not linked yet: Drive.]"))
        self.assertEqual(out["messages"][0].id, "m1")

    def test_nothing_when_all_linked_or_already_noted(self):
        everything = {k: True for kits in linking.ACCOUNTS.values() for k in kits}
        self.assertIsNone(self.run_on([HumanMessage("hi", id="m1")], everything))
        linking._cache = (0.0, [])
        noted = HumanMessage("hi\n\n[Accounts not linked yet: Gmail.]", id="m1")
        self.assertIsNone(self.run_on([noted], {}))
        self.assertIsNone(self.run_on([AIMessage("done")], {}))

    def test_composio_failure_never_blocks(self):
        with mock.patch.object(linking._composio, "available", return_value=True), mock.patch.object(
            linking._composio, "connected", side_effect=RuntimeError("down")
        ):
            self.assertIsNone(linking.NoteUnlinked().before_agent({"messages": [HumanMessage("hi")]}, None))


    def test_ask_to_connect_names_a_known_account(self):
        self.assertIn("Connect Drive button", ask_to_connect("drive"))
        self.assertTrue(ask_to_connect("Dropbox").startswith("Error:"))


if __name__ == "__main__":
    unittest.main()
