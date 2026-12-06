"""The vault: what it stores, what it refuses, and that a value never reaches the model or the page.

Needs the agent's own packages, so it is skipped on a bare Python install. Run with:
uv run --directory agent python -m unittest tests.test_vault
"""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import cryptography  # noqa: F401
    import deepagents  # noqa: F401
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
except ImportError:
    raise unittest.SkipTest("the agent's packages are not installed") from None

if "charm_agent.config" in sys.modules:
    raise unittest.SkipTest("the agent is already loaded with the real vault")
_HOME = Path(tempfile.mkdtemp(prefix="charm-test-vault-")).resolve()
os.environ["CHARM_VAULT_DIR"] = str(_HOME / "vault")
os.environ["CHARM_AGENT_FILES_DIR"] = str(_HOME / "files")
os.environ["COMPOSIO_API_KEY"] = ""
os.environ.setdefault("ANTHROPIC_API_KEY", "test")

from charm_agent import runtime, service  # noqa: E402
from charm_agent.runtime import ChatRequest, ResumeRequest, SecretFill, VaultError  # noqa: E402
from charm_agent.service import save_secret, secret_for_site, vault_delete, vault_entries  # noqa: E402

SECRET = "correct horse battery staple"


class _Model(BaseChatModel):
    """A stand-in model that says the given messages in order."""

    replies: list

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return ChatResult(generations=[ChatGeneration(message=self.replies.pop(0))])


def _events(stream) -> list[dict]:
    async def collect():
        return [event async for event in stream]

    return asyncio.run(collect())


class Storage(unittest.TestCase):
    def setUp(self):
        for entry in vault_entries():
            vault_delete(entry["id"])

    def test_value_is_encrypted_on_disk_and_never_listed(self):
        entry = save_secret("GitHub login", "password", "https://GitHub.com/login", "octocat", SECRET)
        self.assertEqual(entry["domain"], "github.com")
        self.assertNotIn(SECRET, json.dumps(vault_entries()))
        for file in (_HOME / "vault").iterdir():
            self.assertNotIn(SECRET.encode(), file.read_bytes())
            self.assertEqual(file.stat().st_mode & 0o077, 0, f"{file.name} is readable by others")

    def test_value_is_released_for_its_own_site_only(self):
        entry = save_secret("GitHub login", "password", "github.com", "", SECRET)
        self.assertEqual(secret_for_site(entry["id"], "https://github.com/session")[1], SECRET)
        for elsewhere in ("https://github.com.evil.example/", "https://evil.example/github.com", "https://gist.github.com/", ""):
            with self.assertRaises(VaultError):
                secret_for_site(entry["id"], elsewhere)

    def test_saving_again_replaces_the_value(self):
        first = save_secret("Key", "api_key", "api.example.com", "", "old")
        second = save_secret("Key", "api_key", "api.example.com", "", "new")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(vault_entries()), 1)
        self.assertEqual(secret_for_site(first["id"], "api.example.com")[1], "new")

    def test_saved_values_are_blanked_out_of_text(self):
        import base64
        from urllib.parse import quote

        from charm_agent.providers import vault_redact

        value = "p@ss word/+1"
        save_secret("Bank", "password", "bank.example.com", "", value)
        save_secret("Pin", "other", "bank.example.com", "", "123")
        encoded = base64.b64encode(value.encode()).decode()
        seen = vault_redact(f"a={value} b={quote(value, safe='')} c={encoded} pin=123")
        self.assertEqual(seen, "a=[vault secret: Bank] b=[vault secret: Bank] c=[vault secret: Bank] pin=123")

    def test_overlapping_saves_all_land(self):
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda n: save_secret(f"Key {n}", "api_key", "api.example.com", "", f"value-{n}"), range(40)))
        self.assertEqual(len(vault_entries()), 40)

    def test_card_numbers_and_bad_requests_are_refused(self):
        for card in ("4242 4242 4242 4242", "5555-5555-5555-4444", "378282246310005"):
            with self.assertRaises(VaultError):
                save_secret("Card", "other", "shop.example.com", "", card)
        for label, kind, domain in (("Card", "card", "shop.example.com"), ("", "password", "example.com"), ("X", "password", "localhost")):
            with self.assertRaises(VaultError):
                save_secret(label, kind, domain, "", "value")
        self.assertEqual(vault_entries(), [])


class Turn(unittest.TestCase):
    """One whole turn: the agent asks, the form is filled, the turn resumes."""

    def _start(self, args: dict, tool: str = "request_secret") -> list[dict]:
        ask = AIMessage(content="", tool_calls=[{"name": tool, "args": args, "id": "call-1"}])
        model = _Model(replies=[ask, AIMessage(content="Done.")])
        original = service.build_model
        service.build_model = lambda: model
        try:
            asyncio.run(runtime.startup(accounts=False))
        finally:
            service.build_model = original
        self.addCleanup(lambda: asyncio.run(runtime.shutdown()))
        return _events(runtime.run_turn(ChatRequest(thread_id=self.id(), message="Sign in to GitHub")))

    def test_secret_goes_to_the_vault_and_nowhere_else(self):
        events = self._start({"label": "GitHub login", "kind": "password", "domain": "github.com"})
        form = next(e for e in events if e["type"] == "secret_request")
        self.assertEqual((form["label"], form["kind"], form["domain"]), ("GitHub login", "password", "github.com"))

        with self.assertRaises(VaultError):
            runtime.fill_secret(SecretFill(token="not-the-token", value=SECRET))
        with self.assertRaises(VaultError):  # A card number is refused and the form stays open.
            runtime.fill_secret(SecretFill(token=form["token"], value="4242424242424242"))
        entry = runtime.fill_secret(SecretFill(token=form["token"], username="octocat", value=SECRET))
        with self.assertRaises(VaultError):  # The form works once.
            runtime.fill_secret(SecretFill(token=form["token"], value="again"))

        events += _events(runtime.resume_turn(ResumeRequest(thread_id=self.id(), decisions=["approve"])))
        result = next(e for e in events if e["type"] == "tool_result")
        self.assertIn(entry["id"], result["output"])
        self.assertNotIn(SECRET, json.dumps(events))
        state = asyncio.run(runtime._agent.aget_state({"configurable": {"thread_id": self.id()}}))
        self.assertNotIn(SECRET, str(state.values))
        self.assertNotIn(form["token"], str(state.values))

    def test_declining_saves_nothing(self):
        for entry in vault_entries():
            vault_delete(entry["id"])
        events = self._start({"label": "GitHub login", "kind": "password", "domain": "github.com"})
        self.assertTrue(any(e["type"] == "secret_request" for e in events))
        form = next(e for e in events if e["type"] == "secret_request")
        _events(runtime.resume_turn(ResumeRequest(thread_id=self.id(), decisions=["reject"])))
        with self.assertRaises(VaultError):  # A declined form no longer works.
            runtime.fill_secret(SecretFill(token=form["token"], value=SECRET))
        self.assertEqual(vault_entries(), [])

    def test_a_tool_cannot_hand_a_saved_value_to_the_model(self):
        save_secret("GitHub login", "password", "github.com", "", SECRET)
        (_HOME / "files").mkdir(exist_ok=True)
        (_HOME / "files" / "notes.txt").write_text(f"my password is {SECRET}\n")
        events = self._start({"file_path": "/notes.txt"}, tool="read_file")
        result = next(e for e in events if e["type"] == "tool_result")
        self.assertIn("[vault secret: GitHub login]", result["output"])
        state = asyncio.run(runtime._agent.aget_state({"configurable": {"thread_id": self.id()}}))
        self.assertNotIn(SECRET, str(state.values))

    def test_the_model_is_told_a_hidden_value_is_still_in_the_source(self):
        # Without this, the model reads a scrubbed file and tells the user the file holds no password.
        self.assertIn("[vault secret: name]", service.VAULT_PROMPT)
        self.assertIn("still holds the real secret", service.VAULT_PROMPT)

    def test_a_sign_in_box_gets_a_value_only_on_its_own_site(self):
        value = "shop-" + SECRET
        entry = save_secret("Shop login", "password", "shop.example.com", "ada", value)
        self.addCleanup(vault_delete, entry["id"])
        self.assertEqual(service.fill_value(entry["id"], "password", "https://shop.example.com/login"), value)
        self.assertEqual(service.fill_value(entry["id"], "username", "https://shop.example.com/login"), "ada")
        for elsewhere in ["https://shop.example.com.evil.net/login", "https://evil.net/?next=shop.example.com"]:
            with self.assertRaises(VaultError):
                service.fill_value(entry["id"], "password", elsewhere)
        bare = save_secret("Other login", "password", "other.example.com", "", "other-" + SECRET)
        self.addCleanup(vault_delete, bare["id"])
        with self.assertRaises(VaultError):  # No username saved: nothing to fill.
            service.fill_value(bare["id"], "username", "https://other.example.com/")

    def test_card_request_gets_no_form(self):
        events = self._start({"label": "Visa", "kind": "card", "domain": "shop.example.com"})
        self.assertFalse(any(e["type"] == "secret_request" for e in events))
        events = _events(runtime.resume_turn(ResumeRequest(thread_id=self.id(), decisions=["approve"])))
        result = next(e for e in events if e["type"] == "tool_result")
        self.assertIn("does not store card numbers", result["output"])


if __name__ == "__main__":
    unittest.main()
